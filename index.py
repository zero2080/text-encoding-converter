import chardet
import os
import shutil
from pathlib import Path
from typing import Optional, Tuple, List
import multiprocessing as mp
from concurrent.futures import ProcessPoolExecutor, ThreadPoolExecutor, as_completed
import time
import threading
from dataclasses import dataclass
import logging
from datetime import datetime
import json

@dataclass
class ConversionResult:
    """변환 결과를 담는 데이터 클래스"""
    file_path: str
    success: bool
    original_encoding: Optional[str] = None
    confidence: float = 0.0
    error_message: Optional[str] = None
    processing_time: float = 0.0
    file_size: int = 0


class EncodingConverter:
    """텍스트 파일의 인코딩을 확인하고 UTF-8로 변환하는 클래스"""
    
    def __init__(self, max_workers: Optional[int] = None):
        self.supported_encodings = [
            'utf-8', 'cp949', 'euc-kr', 'latin-1', 'ascii',
            'utf-16', 'utf-32', 'gb2312', 'big5', 'shift_jis'
        ]
        # CPU 코어 수의 75% 사용 (시스템 안정성 고려)
        self.max_workers = max_workers or max(1, int(mp.cpu_count() * 0.75))
        self.chunk_size = 8192  # 인코딩 감지용 청크 크기
        self.large_file_threshold = 1024 * 1024  # 1MB 이상을 대용량 파일로 분류
        
        # 로그 설정
        self.log_dir = Path("log")
        self.backup_registry_file = self.log_dir / "backup_registry.json"
        self._setup_logging()
        
    def _setup_logging(self):
        """로깅 시스템 설정"""
        # log 디렉토리 생성
        self.log_dir.mkdir(exist_ok=True)
        
        # 날짜별 로그 파일명
        today = datetime.now().strftime("%Y%m%d")
        log_file = self.log_dir / f"encoding_converter_{today}.log"
        
        # 로거 설정
        self.logger = logging.getLogger('EncodingConverter')
        self.logger.setLevel(logging.INFO)
        
        # 기존 핸들러 제거 (중복 방지)
        for handler in self.logger.handlers[:]:
            self.logger.removeHandler(handler)
        
        # 파일 핸들러
        file_handler = logging.FileHandler(log_file, encoding='utf-8')
        file_handler.setLevel(logging.INFO)
        
        # 콘솔 핸들러 (선택적)
        console_handler = logging.StreamHandler()
        console_handler.setLevel(logging.WARNING)  # 콘솔에는 경고 이상만
        
        # 포맷터 설정
        formatter = logging.Formatter(
            '%(asctime)s - %(levelname)s - %(message)s',
            datefmt='%Y-%m-%d %H:%M:%S'
        )
        file_handler.setFormatter(formatter)
        console_handler.setFormatter(formatter)
        
        # 핸들러 추가
        self.logger.addHandler(file_handler)
        self.logger.addHandler(console_handler)
        
        # 시작 로그
        self.logger.info("="*60)
        self.logger.info("인코딩 변환기 시작")
        self.logger.info(f"시스템 정보: CPU {mp.cpu_count()}코어, 프로세스 {self.max_workers}개 사용")
        self.logger.info("="*60)
    
    def _load_backup_registry(self) -> dict:
        """백업 레지스트리 로드"""
        try:
            if self.backup_registry_file.exists():
                with open(self.backup_registry_file, 'r', encoding='utf-8') as f:
                    return json.load(f)
        except Exception as e:
            self.logger.error(f"백업 레지스트리 로드 실패: {e}")
        return {}
    
    def _save_backup_registry(self, registry: dict):
        """백업 레지스트리 저장"""
        try:
            with open(self.backup_registry_file, 'w', encoding='utf-8') as f:
                json.dump(registry, f, ensure_ascii=False, indent=2)
        except Exception as e:
            self.logger.error(f"백업 레지스트리 저장 실패: {e}")
    
    def _register_backup(self, original_file: str, backup_file: str, original_encoding: str):
        """백업 파일 등록"""
        registry = self._load_backup_registry()
        registry[original_file] = {
            "backup_file": backup_file,
            "original_encoding": original_encoding,
            "backup_time": datetime.now().isoformat(),
            "file_size": os.path.getsize(backup_file) if os.path.exists(backup_file) else 0
        }
        self._save_backup_registry(registry)
        
    def quick_utf8_check(self, file_path: str) -> bool:
        """
        빠른 UTF-8 검사 (파일 시작 부분만 확인)
        
        Args:
            file_path (str): 확인할 파일 경로
            
        Returns:
            bool: UTF-8 여부
        """
        try:
            with open(file_path, 'rb') as file:
                # 처음 4KB만 읽어서 UTF-8 검사
                chunk = file.read(4096)
                if not chunk:
                    return True  # 빈 파일은 UTF-8로 간주
                
                # UTF-8 디코딩 시도
                chunk.decode('utf-8')
                return True
        except (UnicodeDecodeError, OSError):
            return False
    
    def fast_detect_encoding(self, file_path: str) -> Tuple[Optional[str], float]:
        """
        최적화된 빠른 인코딩 감지
        
        Args:
            file_path (str): 확인할 파일 경로
            
        Returns:
            Tuple[Optional[str], float]: (인코딩명, 신뢰도)
        """
        try:
            file_size = os.path.getsize(file_path)
            
            # 파일 크기에 따른 샘플링 전략
            if file_size <= self.chunk_size:
                # 작은 파일: 전체 읽기
                with open(file_path, 'rb') as file:
                    sample_data = file.read()
            elif file_size <= self.large_file_threshold:
                # 중간 파일: 처음 8KB 읽기
                with open(file_path, 'rb') as file:
                    sample_data = file.read(self.chunk_size)
            else:
                # 큰 파일: 처음, 중간, 끝에서 샘플링
                with open(file_path, 'rb') as file:
                    start = file.read(self.chunk_size // 3)
                    file.seek(file_size // 2)
                    middle = file.read(self.chunk_size // 3)
                    file.seek(-self.chunk_size // 3, 2)
                    end = file.read(self.chunk_size // 3)
                    sample_data = start + middle + end
            
            if not sample_data:
                return 'utf-8', 1.0  # 빈 파일
                
            result = chardet.detect(sample_data)
            encoding = result.get('encoding')
            confidence = result.get('confidence', 0.0)
            
            return encoding, confidence
            
        except Exception as e:
            return None, 0.0
    
    def detect_encoding(self, file_path: str) -> Tuple[Optional[str], float]:
        """
        파일의 인코딩을 감지합니다. (기존 호환성을 위해 유지)
        
        Args:
            file_path (str): 확인할 파일 경로
            
        Returns:
            Tuple[Optional[str], float]: (인코딩명, 신뢰도)
        """
        encoding, confidence = self.fast_detect_encoding(file_path)
        print(f"감지된 인코딩: {encoding}")
        print(f"신뢰도: {confidence:.2%}")
        return encoding, confidence
    
    def is_utf8(self, file_path: str) -> bool:
        """
        파일이 이미 UTF-8인지 확인합니다. (기존 호환성을 위해 유지)
        
        Args:
            file_path (str): 확인할 파일 경로
            
        Returns:
            bool: UTF-8 여부
        """
        return self.quick_utf8_check(file_path)
    
    def convert_to_utf8(self, input_path: str, output_path: Optional[str] = None, 
                       backup: bool = True, force_convert: bool = False) -> bool:
        """
        파일을 UTF-8 인코딩으로 변환합니다.
        
        Args:
            input_path (str): 변환할 파일 경로
            output_path (Optional[str]): 출력 파일 경로 (None이면 원본 파일 덮어쓰기)
            backup (bool): 원본 파일 백업 여부
            force_convert (bool): 신뢰도와 상관없이 강제 변환 여부
            
        Returns:
            bool: 변환 성공 여부
        """
        self.logger.info(f"변환 시작: {input_path}")
        
        if not os.path.exists(input_path):
            error_msg = f"파일을 찾을 수 없습니다: {input_path}"
            print(error_msg)
            self.logger.error(error_msg)
            return False
        
        # 이미 UTF-8인지 확인
        if self.is_utf8(input_path):
            msg = "파일이 이미 UTF-8 인코딩입니다."
            print(msg)
            self.logger.info(f"{input_path}: {msg}")
            return True
        
        # 인코딩 감지
        detected_encoding, confidence = self.detect_encoding(input_path)
        self.logger.info(f"{input_path}: 감지된 인코딩={detected_encoding}, 신뢰도={confidence:.2%}")
        
        if not detected_encoding:
            error_msg = "인코딩을 감지할 수 없습니다."
            print(error_msg)
            self.logger.error(f"{input_path}: {error_msg}")
            return False
        
        # 강제 변환이 아닐 때만 신뢰도 확인
        if not force_convert and confidence < 0.7:
            warning_msg = f"⚠️  인코딩 감지 신뢰도가 낮습니다 ({confidence:.2%}). 계속 진행하시겠습니까?"
            print(warning_msg)
            self.logger.warning(f"{input_path}: 낮은 신뢰도 {confidence:.2%}")
            user_input = input("y/N: ").lower()
            if user_input != 'y':
                msg = "변환을 취소했습니다."
                print(msg)
                self.logger.info(f"{input_path}: {msg}")
                return False
        elif force_convert and confidence < 0.7:
            msg = f"🚀 강제 변환 모드: 신뢰도 {confidence:.2%}이지만 변환을 진행합니다."
            print(msg)
            self.logger.info(f"{input_path}: 강제 변환 모드, 신뢰도={confidence:.2%}")
        
        try:
            # 원본 파일 읽기
            with open(input_path, 'r', encoding=detected_encoding, errors='replace') as file:
                content = file.read()
            
            # 출력 경로 설정
            if output_path is None:
                output_path = input_path
                
            # 백업 생성
            backup_path = None
            if backup and output_path == input_path:
                backup_path = f"{input_path}.backup"
                shutil.copy2(input_path, backup_path)
                print(f"백업 파일 생성: {backup_path}")
                self.logger.info(f"백업 생성: {backup_path}")
                
                # 백업 레지스트리에 등록
                self._register_backup(input_path, backup_path, detected_encoding)
            
            # UTF-8로 저장
            with open(output_path, 'w', encoding='utf-8', newline='') as file:
                file.write(content)
            
            success_msg = f"✅ UTF-8 변환 완료: {output_path}"
            encoding_msg = f"원본 인코딩: {detected_encoding} → UTF-8"
            print(success_msg)
            print(encoding_msg)
            self.logger.info(f"{input_path}: 변환 성공, {detected_encoding} → UTF-8")
            
            return True
            
        except Exception as e:
            error_msg = f"❌ 변환 중 오류 발생: {e}"
            print(error_msg)
            self.logger.error(f"{input_path}: 변환 실패 - {e}")
            return False
    
    def batch_convert(self, directory_path: str, file_extension: str = ".txt", 
                     recursive: bool = False, max_depth: int = 10, 
                     force_convert: bool = False, use_multiprocessing: bool = True) -> None:
        """
        디렉토리 내의 모든 텍스트 파일을 UTF-8로 일괄 변환합니다.
        
        Args:
            directory_path (str): 변환할 디렉토리 경로
            file_extension (str): 변환할 파일 확장자
            recursive (bool): 하위 디렉토리까지 재귀 탐색 여부
            max_depth (int): 최대 탐색 깊이 (재귀 시에만 적용)
            force_convert (bool): 신뢰도와 상관없이 강제 변환 여부
            use_multiprocessing (bool): 멀티프로세싱 사용 여부
        """
        self.logger.info(f"일괄 변환 시작: {directory_path}")
        self.logger.info(f"설정: 확장자={file_extension}, 재귀={recursive}, 강제변환={force_convert}, 멀티프로세싱={use_multiprocessing}")
        
        directory = Path(directory_path)
        
        if not directory.exists():
            error_msg = f"디렉토리를 찾을 수 없습니다: {directory_path}"
            print(error_msg)
            self.logger.error(error_msg)
            return
        
        start_time = time.time()
        
        # 파일 검색 (재귀 또는 비재귀)
        if recursive:
            print(f"하위 디렉토리까지 재귀 탐색 중... (최대 깊이: {max_depth})")
            files = self._find_files_recursive(directory, file_extension, max_depth)
        else:
            print("현재 디렉토리에서만 파일 검색 중...")
            files = list(directory.glob(f"*{file_extension}"))
        
        self.logger.info(f"파일 검색 완료: {len(files)}개 파일 발견")
        
        if not files:
            search_scope = "하위 디렉토리를 포함하여" if recursive else "현재 디렉토리에서"
            msg = f"{search_scope} {file_extension} 파일을 찾을 수 없습니다."
            print(msg)
            self.logger.info(msg)
            return
        
        # 파일 목록 및 디렉토리 구조 표시
        self._display_file_structure(files, directory, recursive)
        
        # 변환 모드 및 성능 설정 표시
        mode_text = "🚀 강제 변환 모드" if force_convert else "🔍 일반 변환 모드"
        processing_text = f"⚡ 멀티프로세싱 ({self.max_workers}개 프로세스)" if use_multiprocessing else "🔄 순차 처리"
        print(f"\n{mode_text} | {processing_text}")
        if force_convert:
            print("※ 인코딩 신뢰도와 상관없이 모든 파일을 변환합니다.")
        
        # 사용자 확인
        print(f"\n총 {len(files)}개의 파일을 변환하시겠습니까?")
        user_input = input("y/N: ").lower()
        if user_input != 'y':
            msg = "변환을 취소했습니다."
            print(msg)
            self.logger.info(msg)
            return
        
        # 변환 실행 (멀티프로세싱 또는 순차 처리)
        print(f"\n{'='*60}")
        print(f"변환 시작... ({len(files)}개 파일)")
        print(f"{'='*60}")
        self.logger.info(f"변환 실행 시작: {len(files)}개 파일")
        
        if use_multiprocessing and len(files) > 1:
            results = self._batch_convert_parallel(files, force_convert)
        else:
            results = self._batch_convert_sequential(files, directory, force_convert)
        
        # 결과 분석 및 표시
        end_time = time.time()
        total_time = end_time - start_time
        
        success_count = sum(1 for r in results if r.success)
        failed_files = [r for r in results if not r.success]
        total_size = sum(r.file_size for r in results) / (1024 * 1024)  # MB
        
        print(f"\n{'='*60}")
        print(f"🎉 일괄 변환 완료!")
        print(f"{'='*60}")
        print(f"✅ 성공: {success_count}개")
        print(f"❌ 실패: {len(failed_files)}개") 
        print(f"📄 전체: {len(files)}개")
        print(f"⏱️  총 소요시간: {total_time:.2f}초")
        print(f"📊 처리 속도: {len(files)/total_time:.1f}개/초")
        print(f"💾 총 파일 크기: {total_size:.2f}MB")
        
        if total_size > 0:
            print(f"🚀 처리량: {total_size/total_time:.2f}MB/초")
        
        # 로그에 상세 결과 기록
        self.logger.info(f"일괄 변환 완료: 성공={success_count}, 실패={len(failed_files)}, 소요시간={total_time:.2f}초")
        
        # 성공한 변환들을 백업 레지스트리에 등록
        if success_count > 0:
            for result in results:
                if result.success and result.original_encoding != 'utf-8':
                    backup_path = f"{result.file_path}.backup"
                    if os.path.exists(backup_path):
                        self._register_backup(result.file_path, backup_path, result.original_encoding or 'unknown')
            self.logger.info(f"백업 레지스트리에 {success_count}개 파일 등록 완료")
        
        if failed_files:
            print(f"\n❌ 실패한 파일들:")
            for result in failed_files:
                relative_path = Path(result.file_path).name
                print(f"  - {relative_path}: {result.error_message}")
                self.logger.error(f"변환 실패: {result.file_path} - {result.error_message}")
    
    def _batch_convert_parallel(self, files: List[Path], force_convert: bool) -> List[ConversionResult]:
        """
        멀티프로세싱을 사용한 병렬 변환
        """
        file_paths = [str(f) for f in files]
        results = []
        
        # 진행률 표시용 카운터
        completed = threading.Event()
        progress_counter = {'completed': 0, 'total': len(files)}
        
        def update_progress():
            while not completed.is_set():
                time.sleep(0.5)
                print(f"\r진행률: {progress_counter['completed']}/{progress_counter['total']} "
                      f"({progress_counter['completed']/progress_counter['total']*100:.1f}%)", end='', flush=True)
        
        # 진행률 표시 스레드 시작
        progress_thread = threading.Thread(target=update_progress)
        progress_thread.daemon = True
        progress_thread.start()
        
        try:
            with ProcessPoolExecutor(max_workers=self.max_workers) as executor:
                # 작업 제출
                future_to_path = {
                    executor.submit(_convert_file_worker, path, force_convert): path 
                    for path in file_paths
                }
                
                # 결과 수집
                for future in as_completed(future_to_path):
                    result = future.result()
                    results.append(result)
                    progress_counter['completed'] += 1
                    
        finally:
            completed.set()
            progress_thread.join(timeout=1)
            print()  # 줄바꿈
            
        return results
    
    def _batch_convert_sequential(self, files: List[Path], base_directory: Path, 
                                force_convert: bool) -> List[ConversionResult]:
        """
        순차적 변환 (기존 방식)
        """
        results = []
        
        for i, file_path in enumerate(files, 1):
            relative_path = file_path.relative_to(base_directory)
            print(f"\n[{i}/{len(files)}] 처리 중: {relative_path}")
            
            start_time = time.time()
            success = self.convert_to_utf8(str(file_path), force_convert=force_convert)
            processing_time = time.time() - start_time
            
            file_size = os.path.getsize(str(file_path)) if os.path.exists(str(file_path)) else 0
            
            result = ConversionResult(
                file_path=str(file_path),
                success=success,
                processing_time=processing_time,
                file_size=file_size
            )
            results.append(result)
        
        return results
    
    def _find_files_recursive(self, directory: Path, file_extension: str, 
                            max_depth: int) -> list:
        """
        재귀적으로 파일을 찾습니다.
        
        Args:
            directory (Path): 검색할 디렉토리
            file_extension (str): 파일 확장자
            max_depth (int): 최대 탐색 깊이
            
        Returns:
            list: 찾은 파일들의 Path 객체 리스트
        """
        files = []
        
        try:
            # rglob을 사용한 재귀 검색
            pattern = f"**/*{file_extension}"
            all_files = directory.rglob(pattern)
            
            for file_path in all_files:
                # 탐색 깊이 확인
                try:
                    relative_path = file_path.relative_to(directory)
                    depth = len(relative_path.parts) - 1  # 파일명 제외한 디렉토리 깊이
                    
                    if depth <= max_depth:
                        files.append(file_path)
                except ValueError:
                    # relative_to 실패 시 스킵
                    continue
                    
        except Exception as e:
            print(f"파일 검색 중 오류 발생: {e}")
        
        return files
    
    def _display_file_structure(self, files: list, base_directory: Path, 
                               recursive: bool) -> None:
        """
        찾은 파일들의 디렉토리 구조를 표시합니다.
        
        Args:
            files (list): 파일 목록
            base_directory (Path): 기준 디렉토리
            recursive (bool): 재귀 탐색 여부
        """
        if not recursive or len(files) <= 20:
            print(f"\n찾은 파일 목록:")
            for file_path in files:
                try:
                    relative_path = file_path.relative_to(base_directory)
                    print(f"  📄 {relative_path}")
                except ValueError:
                    print(f"  📄 {file_path.name}")
        else:
            # 파일이 많을 때는 디렉토리별 통계만 표시
            dir_stats = {}
            for file_path in files:
                try:
                    relative_path = file_path.relative_to(base_directory)
                    dir_name = str(relative_path.parent) if relative_path.parent.name else "."
                    dir_stats[dir_name] = dir_stats.get(dir_name, 0) + 1
                except ValueError:
                    continue
            
            print(f"\n디렉토리별 파일 수:")
            for dir_name, count in sorted(dir_stats.items()):
                print(f"  📁 {dir_name}: {count}개 파일")
    
    def restore_from_backup(self, directory_path: str = None, 
                           target_file: str = None, restore_all: bool = False) -> None:
        """
        백업 파일에서 원상복구합니다.
        
        Args:
            directory_path (str): 복구할 디렉토리 경로
            target_file (str): 특정 파일만 복구
            restore_all (bool): 모든 백업 파일 복구
        """
        self.logger.info("백업 복구 시작")
        registry = self._load_backup_registry()
        
        if not registry:
            print("복구할 백업 파일이 없습니다.")
            self.logger.info("복구할 백업 파일 없음")
            return
        
        # 복구 대상 파일 필터링
        candidates = {}
        
        if target_file:
            # 특정 파일 복구
            abs_target = os.path.abspath(target_file)
            for orig_file, backup_info in registry.items():
                if os.path.abspath(orig_file) == abs_target:
                    candidates[orig_file] = backup_info
        elif directory_path:
            # 디렉토리 내 파일들 복구
            abs_dir = os.path.abspath(directory_path)
            for orig_file, backup_info in registry.items():
                if os.path.abspath(orig_file).startswith(abs_dir):
                    candidates[orig_file] = backup_info
        elif restore_all:
            # 모든 백업 파일 복구
            candidates = registry.copy()
        
        if not candidates:
            print("복구할 백업 파일을 찾을 수 없습니다.")
            self.logger.info("복구 대상 파일 없음")
            return
        
        # 복구 가능한 파일 목록 표시
        valid_candidates = {}
        print(f"\n📋 복구 가능한 파일 목록:")
        print(f"{'='*60}")
        
        for i, (orig_file, backup_info) in enumerate(candidates.items(), 1):
            backup_file = backup_info['backup_file']
            backup_time = backup_info.get('backup_time', '알 수 없음')
            original_encoding = backup_info.get('original_encoding', '알 수 없음')
            
            # 백업 파일 존재 확인
            if os.path.exists(backup_file):
                valid_candidates[str(i)] = (orig_file, backup_info)
                print(f"{i:2d}. {orig_file}")
                print(f"    백업시간: {backup_time}")
                print(f"    원본인코딩: {original_encoding}")
                print(f"    백업파일: {backup_file}")
                print()
            else:
                self.logger.warning(f"백업 파일 없음: {backup_file}")
        
        if not valid_candidates:
            print("❌ 유효한 백업 파일이 없습니다.")
            self.logger.error("유효한 백업 파일 없음")
            return
        
        # 사용자 선택
        if not restore_all and not target_file:
            print("복구할 파일을 선택하세요:")
            print("a) 모든 파일 복구")
            print("q) 취소")
            print("숫자) 특정 파일 복구")
            
            choice = input("\n선택: ").strip().lower()
            
            if choice == 'q':
                print("복구를 취소했습니다.")
                self.logger.info("사용자가 복구 취소")
                return
            elif choice == 'a':
                selected_files = valid_candidates
            elif choice in valid_candidates:
                selected_files = {choice: valid_candidates[choice]}
            else:
                print("❌ 잘못된 선택입니다.")
                return
        else:
            selected_files = valid_candidates
        
        # 복구 실행
        print(f"\n🔄 복구 시작...")
        success_count = 0
        failed_files = []
        
        for key, (orig_file, backup_info) in selected_files.items():
            backup_file = backup_info['backup_file']
            original_encoding = backup_info.get('original_encoding', '알 수 없음')
            
            try:
                # 현재 파일을 임시 백업 (복구 실패 시 롤백용)
                temp_backup = f"{orig_file}.restore_temp"
                if os.path.exists(orig_file):
                    shutil.copy2(orig_file, temp_backup)
                
                # 백업에서 복구
                shutil.copy2(backup_file, orig_file)
                
                # 임시 백업 삭제
                if os.path.exists(temp_backup):
                    os.remove(temp_backup)
                
                print(f"✅ 복구 완료: {orig_file}")
                self.logger.info(f"복구 성공: {orig_file} (인코딩: {original_encoding})")
                success_count += 1
                
                # 레지스트리에서 제거 (선택사항)
                # del registry[orig_file]
                
            except Exception as e:
                # 실패 시 롤백
                if os.path.exists(temp_backup):
                    shutil.copy2(temp_backup, orig_file)
                    os.remove(temp_backup)
                
                error_msg = f"❌ 복구 실패: {orig_file} - {e}"
                print(error_msg)
                self.logger.error(f"복구 실패: {orig_file} - {e}")
                failed_files.append(orig_file)
        
        # 결과 요약
        print(f"\n{'='*50}")
        print(f"🎉 복구 완료!")
        print(f"✅ 성공: {success_count}개")
        print(f"❌ 실패: {len(failed_files)}개")
        
        if failed_files:
            print(f"\n❌ 실패한 파일들:")
            for failed_file in failed_files:
                print(f"  - {failed_file}")
        
        self.logger.info(f"복구 완료: 성공 {success_count}개, 실패 {len(failed_files)}개")
    
    def list_backup_files(self, directory_path: str = None) -> None:
        """
        백업 파일 목록을 표시합니다.
        
        Args:
            directory_path (str): 특정 디렉토리의 백업만 표시
        """
        registry = self._load_backup_registry()
        
        if not registry:
            print("백업 파일이 없습니다.")
            return
        
        # 필터링
        if directory_path:
            abs_dir = os.path.abspath(directory_path)
            filtered_registry = {
                orig_file: backup_info 
                for orig_file, backup_info in registry.items()
                if os.path.abspath(orig_file).startswith(abs_dir)
            }
        else:
            filtered_registry = registry
        
        if not filtered_registry:
            print(f"'{directory_path}' 디렉토리에 백업 파일이 없습니다.")
            return
        
        print(f"\n📋 백업 파일 목록:")
        print(f"{'='*80}")
        
        total_size = 0
        valid_count = 0
        
        for orig_file, backup_info in filtered_registry.items():
            backup_file = backup_info['backup_file']
            backup_time = backup_info.get('backup_time', '알 수 없음')
            original_encoding = backup_info.get('original_encoding', '알 수 없음')
            file_size = backup_info.get('file_size', 0)
            
            status = "✅ 존재" if os.path.exists(backup_file) else "❌ 없음"
            if os.path.exists(backup_file):
                valid_count += 1
                total_size += file_size
            
            print(f"원본: {orig_file}")
            print(f"백업: {backup_file} [{status}]")
            print(f"시간: {backup_time}")
            print(f"인코딩: {original_encoding}")
            print(f"크기: {file_size:,} bytes")
            print("-" * 80)
        
        print(f"\n📊 통계:")
        print(f"전체 백업: {len(filtered_registry)}개")
        print(f"유효 백업: {valid_count}개")
        print(f"총 크기: {total_size:,} bytes ({total_size/1024/1024:.2f} MB)")
    
    def cleanup_backup_files(self, directory_path: str = None, older_than_days: int = 30) -> None:
        """
        오래된 백업 파일을 정리합니다.
        
        Args:
            directory_path (str): 정리할 디렉토리
            older_than_days (int): 며칠 이전 백업 삭제
        """
        registry = self._load_backup_registry()
        
        if not registry:
            print("정리할 백업 파일이 없습니다.")
            return
        
        cutoff_time = datetime.now().timestamp() - (older_than_days * 24 * 3600)
        cleanup_candidates = []
        
        for orig_file, backup_info in registry.items():
            # 디렉토리 필터링
            if directory_path:
                abs_dir = os.path.abspath(directory_path)
                if not os.path.abspath(orig_file).startswith(abs_dir):
                    continue
            
            # 날짜 확인
            backup_time_str = backup_info.get('backup_time')
            if backup_time_str:
                try:
                    backup_time = datetime.fromisoformat(backup_time_str).timestamp()
                    if backup_time < cutoff_time:
                        cleanup_candidates.append((orig_file, backup_info))
                except:
                    pass
        
        if not cleanup_candidates:
            print(f"{older_than_days}일 이전의 백업 파일이 없습니다.")
            return
        
        print(f"\n🧹 {older_than_days}일 이전 백업 파일 정리:")
        print(f"{'='*60}")
        
        for orig_file, backup_info in cleanup_candidates:
            backup_file = backup_info['backup_file']
            backup_time = backup_info.get('backup_time', '알 수 없음')
            print(f"  - {backup_file} ({backup_time})")
        
        confirm = input(f"\n{len(cleanup_candidates)}개 파일을 삭제하시겠습니까? (y/N): ")
        if confirm.lower() != 'y':
            print("정리를 취소했습니다.")
            return
        
        # 정리 실행
        deleted_count = 0
        for orig_file, backup_info in cleanup_candidates:
            backup_file = backup_info['backup_file']
            try:
                if os.path.exists(backup_file):
                    os.remove(backup_file)
                    deleted_count += 1
                
                # 레지스트리에서 제거
                del registry[orig_file]
                
            except Exception as e:
                self.logger.error(f"백업 파일 삭제 실패: {backup_file} - {e}")
        
        # 레지스트리 저장
        self._save_backup_registry(registry)
        
    def remove_backup_files(self, directory_path: str = None, 
                           target_file: str = None, remove_all: bool = False) -> None:
        """
        백업 파일을 제거합니다.
        
        Args:
            directory_path (str): 제거할 디렉토리의 백업들
            target_file (str): 특정 파일의 백업만 제거
            remove_all (bool): 모든 백업 파일 제거
        """
        self.logger.info("백업 파일 제거 시작")
        registry = self._load_backup_registry()
        
        if not registry:
            print("제거할 백업 파일이 없습니다.")
            self.logger.info("제거할 백업 파일 없음")
            return
        
        # 제거 대상 파일 필터링
        candidates = {}
        
        if target_file:
            # 특정 파일의 백업 제거
            abs_target = os.path.abspath(target_file)
            for orig_file, backup_info in registry.items():
                if os.path.abspath(orig_file) == abs_target:
                    candidates[orig_file] = backup_info
        elif directory_path:
            # 디렉토리 내 백업들 제거
            abs_dir = os.path.abspath(directory_path)
            for orig_file, backup_info in registry.items():
                if os.path.abspath(orig_file).startswith(abs_dir):
                    candidates[orig_file] = backup_info
        elif remove_all:
            # 모든 백업 파일 제거
            candidates = registry.copy()
        
        if not candidates:
            print("제거할 백업 파일을 찾을 수 없습니다.")
            self.logger.info("제거 대상 파일 없음")
            return
        
        # 제거 가능한 파일 목록 표시
        valid_candidates = {}
        print(f"\n🗑️  제거 가능한 백업 파일 목록:")
        print(f"{'='*60}")
        
        total_size = 0
        for i, (orig_file, backup_info) in enumerate(candidates.items(), 1):
            backup_file = backup_info['backup_file']
            backup_time = backup_info.get('backup_time', '알 수 없음')
            original_encoding = backup_info.get('original_encoding', '알 수 없음')
            file_size = backup_info.get('file_size', 0)
            
            # 백업 파일 존재 확인
            if os.path.exists(backup_file):
                actual_size = os.path.getsize(backup_file)
                valid_candidates[str(i)] = (orig_file, backup_info)
                total_size += actual_size
                
                print(f"{i:2d}. {orig_file}")
                print(f"    백업파일: {backup_file}")
                print(f"    백업시간: {backup_time}")
                print(f"    원본인코딩: {original_encoding}")
                print(f"    파일크기: {actual_size:,} bytes")
                print()
            else:
                self.logger.warning(f"백업 파일 없음 (레지스트리만 정리): {backup_file}")
                # 파일이 없는 경우도 레지스트리에서 제거 대상에 포함
                valid_candidates[str(i)] = (orig_file, backup_info)
        
        if not valid_candidates:
            print("❌ 제거할 백업 파일이 없습니다.")
            self.logger.error("제거할 백업 파일 없음")
            return
        
        print(f"📊 총 {len(valid_candidates)}개 백업, 총 크기: {total_size:,} bytes ({total_size/1024/1024:.2f} MB)")
        
        # 사용자 선택
        if not remove_all and not target_file:
            print("\n제거할 백업을 선택하세요:")
            print("a) 표시된 모든 백업 제거")
            print("q) 취소")
            print("숫자) 특정 백업만 제거")
            
            choice = input("\n선택: ").strip().lower()
            
            if choice == 'q':
                print("제거를 취소했습니다.")
                self.logger.info("사용자가 제거 취소")
                return
            elif choice == 'a':
                selected_files = valid_candidates
            elif choice in valid_candidates:
                selected_files = {choice: valid_candidates[choice]}
            else:
                print("❌ 잘못된 선택입니다.")
                return
        else:
            selected_files = valid_candidates
        
        # 최종 확인
        if len(selected_files) > 1:
            confirm_msg = f"⚠️  {len(selected_files)}개의 백업 파일을 영구 삭제하시겠습니까?"
        else:
            confirm_msg = "⚠️  이 백업 파일을 영구 삭제하시겠습니까?"
            
        print(f"\n{confirm_msg}")
        print("※ 삭제된 백업은 복구할 수 없습니다!")
        final_confirm = input("정말 삭제하시겠습니까? (DELETE 입력): ").strip()
        
        if final_confirm != 'DELETE':
            print("제거를 취소했습니다.")
            self.logger.info("사용자가 최종 확인에서 제거 취소")
            return
        
        # 제거 실행
        print(f"\n🗑️  백업 파일 제거 중...")
        removed_count = 0
        failed_removals = []
        registry_updates = []
        
        for key, (orig_file, backup_info) in selected_files.items():
            backup_file = backup_info['backup_file']
            
            try:
                # 백업 파일 삭제 (존재하는 경우)
                if os.path.exists(backup_file):
                    os.remove(backup_file)
                    print(f"✅ 삭제 완료: {backup_file}")
                    self.logger.info(f"백업 파일 삭제: {backup_file}")
                else:
                    print(f"⚠️  파일 없음 (레지스트리만 정리): {backup_file}")
                    self.logger.warning(f"백업 파일 없음, 레지스트리만 정리: {backup_file}")
                
                # 레지스트리에서 제거 예약
                registry_updates.append(orig_file)
                removed_count += 1
                
            except Exception as e:
                error_msg = f"❌ 삭제 실패: {backup_file} - {e}"
                print(error_msg)
                self.logger.error(f"백업 파일 삭제 실패: {backup_file} - {e}")
                failed_removals.append(backup_file)
        
        # 성공한 항목들을 레지스트리에서 제거
        if registry_updates:
            updated_registry = registry.copy()
            for orig_file in registry_updates:
                if orig_file in updated_registry:
                    del updated_registry[orig_file]
            
            self._save_backup_registry(updated_registry)
            self.logger.info(f"백업 레지스트리에서 {len(registry_updates)}개 항목 제거")
        
        # 결과 요약
        print(f"\n{'='*50}")
        print(f"🗑️  백업 제거 완료!")
        print(f"✅ 제거 성공: {removed_count}개")
        print(f"❌ 제거 실패: {len(failed_removals)}개")
        
        if failed_removals:
            print(f"\n❌ 제거 실패한 파일들:")
            for failed_file in failed_removals:
                print(f"  - {failed_file}")
        
        self.logger.info(f"백업 제거 완료: 성공 {removed_count}개, 실패 {len(failed_removals)}개")
    
    def cleanup_all_backup_files(self) -> None:
        """
        모든 .backup 파일을 검색하여 정리합니다. (레지스트리에 없는 파일들도 포함)
        """
        self.logger.info("전체 백업 파일 검색 및 정리 시작")
        
        print("\n🔍 시스템 전체에서 .backup 파일 검색 중...")
        
        # 현재 디렉토리부터 시작해서 .backup 파일 검색
        current_dir = Path.cwd()
        backup_files = []
        
        try:
            # 현재 디렉토리와 하위 디렉토리에서 .backup 파일 검색
            for backup_file in current_dir.rglob("*.backup"):
                if backup_file.is_file():
                    backup_files.append(backup_file)
        except Exception as e:
            self.logger.error(f"백업 파일 검색 오류: {e}")
            print(f"❌ 검색 오류: {e}")
            return
        
        if not backup_files:
            print("검색된 .backup 파일이 없습니다.")
            self.logger.info("검색된 백업 파일 없음")
            return
        
        # 레지스트리와 비교
        registry = self._load_backup_registry()
        registered_backups = {info['backup_file'] for info in registry.values()}
        
        # 분류
        registered_files = []
        orphaned_files = []
        
        for backup_file in backup_files:
            if str(backup_file) in registered_backups:
                registered_files.append(backup_file)
            else:
                orphaned_files.append(backup_file)
        
        print(f"\n📊 백업 파일 검색 결과:")
        print(f"등록된 백업: {len(registered_files)}개")
        print(f"미등록 백업: {len(orphaned_files)}개")
        print(f"총 백업 파일: {len(backup_files)}개")
        
        if orphaned_files:
            print(f"\n🚫 미등록 백업 파일들:")
            total_orphaned_size = 0
            for i, backup_file in enumerate(orphaned_files, 1):
                size = backup_file.stat().st_size
                modified = datetime.fromtimestamp(backup_file.stat().st_mtime)
                total_orphaned_size += size
                print(f"{i:2d}. {backup_file}")
                print(f"    크기: {size:,} bytes")
                print(f"    수정일: {modified.strftime('%Y-%m-%d %H:%M:%S')}")
                print()
            
            print(f"미등록 백업 총 크기: {total_orphaned_size:,} bytes ({total_orphaned_size/1024/1024:.2f} MB)")
            
            # 미등록 백업 처리 옵션
            print(f"\n미등록 백업 파일 처리:")
            print("1. 모든 미등록 백업 삭제")
            print("2. 미등록 백업을 레지스트리에 등록")
            print("3. 아무것도 하지 않음")
            
            orphan_choice = input("선택하세요 (1-3): ").strip()
            
            if orphan_choice == '1':
                confirm = input("⚠️  모든 미등록 백업을 삭제하시겠습니까? (DELETE 입력): ").strip()
                if confirm == 'DELETE':
                    deleted_count = 0
                    for backup_file in orphaned_files:
                        try:
                            backup_file.unlink()
                            deleted_count += 1
                            self.logger.info(f"미등록 백업 삭제: {backup_file}")
                        except Exception as e:
                            self.logger.error(f"미등록 백업 삭제 실패: {backup_file} - {e}")
                    
                    print(f"✅ {deleted_count}개 미등록 백업을 삭제했습니다.")
                    self.logger.info(f"미등록 백업 정리 완료: {deleted_count}개 삭제")
                else:
                    print("삭제를 취소했습니다.")
            
            elif orphan_choice == '2':
                # 미등록 백업을 레지스트리에 등록 시도
                registered_count = 0
                for backup_file in orphaned_files:
                    # .backup 확장자 제거하여 원본 파일 경로 추정
                    original_file = str(backup_file)[:-7]  # .backup 제거
                    if os.path.exists(original_file):
                        try:
                            # 백업 파일에서 인코딩 감지
                            encoding, _ = self.fast_detect_encoding(str(backup_file))
                            self._register_backup(original_file, str(backup_file), encoding or 'unknown')
                            registered_count += 1
                            self.logger.info(f"미등록 백업 등록: {backup_file}")
                        except Exception as e:
                            self.logger.error(f"미등록 백업 등록 실패: {backup_file} - {e}")
                
                print(f"✅ {registered_count}개 백업을 레지스트리에 등록했습니다.")
                self.logger.info(f"미등록 백업 등록 완료: {registered_count}개")
        
        # 등록된 백업 파일들도 정리 옵션 제공
        if registered_files:
            print(f"\n📋 등록된 백업 파일 정리:")
            cleanup_choice = input("등록된 백업도 정리하시겠습니까? (y/N): ").lower()
            if cleanup_choice == 'y':
                self.remove_backup_files(remove_all=True)
    
    def get_directory_stats(self, directory_path: str, file_extension: str = ".txt") -> dict:
        """
        디렉토리의 파일 통계를 반환합니다.
        
        Args:
            directory_path (str): 분석할 디렉토리 경로
            file_extension (str): 대상 파일 확장자
            
        Returns:
            dict: 통계 정보
        """
        directory = Path(directory_path)
        
        if not directory.exists():
            return {"error": "디렉토리를 찾을 수 없습니다"}
        
        stats = {
            "total_files": 0,
            "utf8_files": 0,
            "non_utf8_files": 0,
            "directories": set(),
            "encodings": {}
        }
        
        # 재귀적으로 모든 파일 검색
        files = self._find_files_recursive(directory, file_extension, 10)
        stats["total_files"] = len(files)
        
        self.logger.info(f"디렉토리 통계 분석 시작: {directory_path} ({len(files)}개 파일)")
        
        for file_path in files:
            # 디렉토리 추가
            try:
                relative_dir = str(file_path.parent.relative_to(directory))
                stats["directories"].add(relative_dir)
            except ValueError:
                pass
            
            # 인코딩 확인
            if self.is_utf8(str(file_path)):
                stats["utf8_files"] += 1
            else:
                stats["non_utf8_files"] += 1
                encoding, _ = self.fast_detect_encoding(str(file_path))
                if encoding:
                    stats["encodings"][encoding] = stats["encodings"].get(encoding, 0) + 1
        
        stats["directories"] = len(stats["directories"])
        self.logger.info(f"통계 분석 완료: UTF-8={stats['utf8_files']}, 변환필요={stats['non_utf8_files']}")
        return stats
        """
        디렉토리의 파일 통계를 반환합니다.
        
        Args:
            directory_path (str): 분석할 디렉토리 경로
            file_extension (str): 대상 파일 확장자
            
        Returns:
            dict: 통계 정보
        """
        directory = Path(directory_path)
        
        if not directory.exists():
            return {"error": "디렉토리를 찾을 수 없습니다"}
        
        stats = {
            "total_files": 0,
            "utf8_files": 0,
            "non_utf8_files": 0,
            "directories": set(),
            "encodings": {}
        }
        
        # 재귀적으로 모든 파일 검색
        files = self._find_files_recursive(directory, file_extension, 10)
        stats["total_files"] = len(files)
        
        for file_path in files:
            # 디렉토리 추가
            stats["directories"].add(str(file_path.parent.relative_to(directory)))
            
            # 인코딩 확인
            if self.is_utf8(str(file_path)):
                stats["utf8_files"] += 1
            else:
                stats["non_utf8_files"] += 1
                encoding, _ = self.detect_encoding(str(file_path))
                if encoding:
                    stats["encodings"][encoding] = stats["encodings"].get(encoding, 0) + 1
        
        stats["directories"] = len(stats["directories"])
        return stats


# 멀티프로세싱을 위한 독립 함수 (클래스 외부에 정의)
def _convert_file_worker(file_path: str, force_convert: bool) -> ConversionResult:
    """
    멀티프로세싱 워커 함수
    """
    start_time = time.time()
    
    try:
        # 임시 converter 인스턴스 생성
        converter = EncodingConverter()
        
        # 파일 크기 확인
        file_size = os.path.getsize(file_path)
        
        # UTF-8 빠른 검사
        if converter.quick_utf8_check(file_path):
            return ConversionResult(
                file_path=file_path,
                success=True,
                original_encoding='utf-8',
                confidence=1.0,
                processing_time=time.time() - start_time,
                file_size=file_size
            )
        
        # 인코딩 감지
        detected_encoding, confidence = converter.fast_detect_encoding(file_path)
        
        if not detected_encoding:
            return ConversionResult(
                file_path=file_path,
                success=False,
                error_message="인코딩을 감지할 수 없음",
                processing_time=time.time() - start_time,
                file_size=file_size
            )
        
        # 신뢰도 확인 (강제 변환이 아닐 때만)
        if not force_convert and confidence < 0.7:
            return ConversionResult(
                file_path=file_path,
                success=False,
                original_encoding=detected_encoding,
                confidence=confidence,
                error_message=f"신뢰도 부족 ({confidence:.2%})",
                processing_time=time.time() - start_time,
                file_size=file_size
            )
        
        # 파일 변환
        with open(file_path, 'r', encoding=detected_encoding, errors='replace') as file:
            content = file.read()
        
        # 백업 생성
        backup_path = f"{file_path}.backup"
        shutil.copy2(file_path, backup_path)
        
        # UTF-8로 저장
        with open(file_path, 'w', encoding='utf-8', newline='') as file:
            file.write(content)
        
        # 백업 등록 (멀티프로세싱에서는 레지스트리 직접 조작이 어려우므로 결과에만 포함)
        return ConversionResult(
            file_path=file_path,
            success=True,
            original_encoding=detected_encoding,
            confidence=confidence,
            processing_time=time.time() - start_time,
            file_size=file_size
        )
        
    except Exception as e:
        return ConversionResult(
            file_path=file_path,
            success=False,
            error_message=str(e),
            processing_time=time.time() - start_time,
            file_size=os.path.getsize(file_path) if os.path.exists(file_path) else 0
        )


def main():
    """메인 실행 함수"""
    converter = EncodingConverter()
    
    # 시작 시 성능 정보 표시
    print(f"💻 시스템 정보: CPU {mp.cpu_count()}코어, 사용할 프로세스: {converter.max_workers}개")
    print(f"📁 로그 디렉토리: {converter.log_dir.absolute()}")
    
    while True:
        print("\n=== 텍스트 파일 인코딩 변환기 ⚡ (고성능 버전) ===")
        print("1. 단일 파일 변환")
        print("2. 디렉토리 일괄 변환 (현재 디렉토리만)")
        print("3. 디렉토리 재귀 변환 (하위 디렉토리 포함)")
        print("4. 인코딩만 확인")
        print("5. 디렉토리 통계 보기")
        print("6. 성능 설정 변경")
        print("7. 백업 파일에서 복구")
        print("8. 백업 파일 목록 보기")
        print("9. 백업 파일 제거")
        print("10. 백업 파일 정리 (오래된 백업)")
        print("11. 전체 백업 파일 정리 (.backup 파일 검색)")
        print("12. 로그 파일 보기")
        print("13. 종료")
        
        choice = input("\n선택하세요 (1-13): ").strip()
        
        if choice == '1':
            file_path = input("파일 경로를 입력하세요: ").strip()
            force_input = input("신뢰도와 상관없이 강제 변환하시겠습니까? (y/N): ").lower()
            force_convert = force_input == 'y'
            converter.convert_to_utf8(file_path, force_convert=force_convert)
            
        elif choice == '2':
            dir_path = input("디렉토리 경로를 입력하세요: ").strip()
            extension = input("파일 확장자를 입력하세요 (기본값: .txt): ").strip()
            if not extension:
                extension = ".txt"
            
            # 강제 변환 여부 확인
            force_input = input("신뢰도와 상관없이 강제 변환하시겠습니까? (y/N): ").lower()
            force_convert = force_input == 'y'
            
            # 멀티프로세싱 여부 확인 (기본값: 사용)
            mp_input = input("멀티프로세싱을 사용하시겠습니까? (Y/n): ").lower()
            use_mp = mp_input != 'n'
            
            converter.batch_convert(dir_path, extension, recursive=False, 
                                  force_convert=force_convert, use_multiprocessing=use_mp)
            
        elif choice == '3':
            dir_path = input("디렉토리 경로를 입력하세요: ").strip()
            extension = input("파일 확장자를 입력하세요 (기본값: .txt): ").strip()
            if not extension:
                extension = ".txt"
            
            # 최대 탐색 깊이 설정
            depth_input = input("최대 탐색 깊이를 입력하세요 (기본값: 10): ").strip()
            try:
                max_depth = int(depth_input) if depth_input else 10
            except ValueError:
                max_depth = 10
                print("잘못된 입력입니다. 기본값 10을 사용합니다.")
            
            # 강제 변환 여부 확인
            force_input = input("신뢰도와 상관없이 강제 변환하시겠습니까? (y/N): ").lower()
            force_convert = force_input == 'y'
            
            # 멀티프로세싱 여부 확인 (기본값: 사용)
            mp_input = input("멀티프로세싱을 사용하시겠습니까? (Y/n): ").lower()
            use_mp = mp_input != 'n'
            
            converter.batch_convert(dir_path, extension, recursive=True, max_depth=max_depth, 
                                  force_convert=force_convert, use_multiprocessing=use_mp)
            
        elif choice == '4':
            file_path = input("파일 경로를 입력하세요: ").strip()
            if os.path.exists(file_path):
                converter.detect_encoding(file_path)
                if converter.is_utf8(file_path):
                    print("✅ 이 파일은 UTF-8 인코딩입니다.")
                else:
                    print("❌ 이 파일은 UTF-8 인코딩이 아닙니다.")
            else:
                print("파일을 찾을 수 없습니다.")
                
        elif choice == '5':
            dir_path = input("분석할 디렉토리 경로를 입력하세요: ").strip()
            extension = input("파일 확장자를 입력하세요 (기본값: .txt): ").strip()
            if not extension:
                extension = ".txt"
            
            print("\n📊 디렉토리 분석 중...")
            stats = converter.get_directory_stats(dir_path, extension)
            
            if "error" in stats:
                print(f"❌ {stats['error']}")
            else:
                print(f"\n{'='*40}")
                print(f"📁 디렉토리 통계")
                print(f"{'='*40}")
                print(f"📄 전체 파일 수: {stats['total_files']}개")
                print(f"✅ UTF-8 파일: {stats['utf8_files']}개")
                print(f"❌ 변환 필요: {stats['non_utf8_files']}개")
                print(f"📁 하위 디렉토리: {stats['directories']}개")
                
                if stats['encodings']:
                    print(f"\n🔤 발견된 인코딩:")
                    for encoding, count in sorted(stats['encodings'].items()):
                        print(f"  - {encoding}: {count}개 파일")
                
                if stats['non_utf8_files'] > 0:
                    print(f"\n💡 {stats['non_utf8_files']}개 파일이 변환이 필요합니다.")
                    convert_choice = input("지금 일괄 변환하시겠습니까? (y/N): ").lower()
                    if convert_choice == 'y':
                        force_input = input("신뢰도와 상관없이 강제 변환하시겠습니까? (y/N): ").lower()
                        force_convert = force_input == 'y'
                        
                        mp_input = input("멀티프로세싱을 사용하시겠습니까? (Y/n): ").lower()
                        use_mp = mp_input != 'n'
                        
                        converter.batch_convert(dir_path, extension, recursive=True, 
                                              force_convert=force_convert, use_multiprocessing=use_mp)
                
        elif choice == '6':
            print(f"\n⚙️  현재 성능 설정")
            print(f"CPU 코어 수: {mp.cpu_count()}개")
            print(f"사용 중인 프로세스 수: {converter.max_workers}개")
            print(f"청크 크기: {converter.chunk_size:,} bytes")
            print(f"대용량 파일 기준: {converter.large_file_threshold:,} bytes ({converter.large_file_threshold//1024//1024}MB)")
            
            print(f"\n설정을 변경하시겠습니까?")
            change_choice = input("y/N: ").lower()
            if change_choice == 'y':
                # 프로세스 수 변경
                workers_input = input(f"프로세스 수 (현재: {converter.max_workers}, 최대: {mp.cpu_count()}): ").strip()
                if workers_input.isdigit():
                    new_workers = min(int(workers_input), mp.cpu_count())
                    converter.max_workers = max(1, new_workers)
                    print(f"프로세스 수를 {converter.max_workers}개로 변경했습니다.")
                
                # 청크 크기 변경
                chunk_input = input(f"청크 크기 (현재: {converter.chunk_size}, KB 단위): ").strip()
                if chunk_input.isdigit():
                    new_chunk = int(chunk_input) * 1024
                    converter.chunk_size = max(1024, new_chunk)  # 최소 1KB
                    print(f"청크 크기를 {converter.chunk_size:,} bytes로 변경했습니다.")
        
        elif choice == '7':
            print("\n🔄 백업 파일에서 복구")
            print("1. 특정 파일 복구")
            print("2. 디렉토리 내 모든 백업 복구")
            print("3. 전체 백업 복구")
            
            restore_choice = input("선택하세요 (1-3): ").strip()
            
            if restore_choice == '1':
                file_path = input("복구할 파일 경로를 입력하세요: ").strip()
                converter.restore_from_backup(target_file=file_path)
            elif restore_choice == '2':
                dir_path = input("복구할 디렉토리 경로를 입력하세요: ").strip()
                converter.restore_from_backup(directory_path=dir_path)
            elif restore_choice == '3':
                confirm = input("⚠️  모든 백업 파일을 복구하시겠습니까? (y/N): ").lower()
                if confirm == 'y':
                    converter.restore_from_backup(restore_all=True)
                else:
                    print("복구를 취소했습니다.")
            else:
                print("잘못된 선택입니다.")
        
        elif choice == '8':
            print("\n📋 백업 파일 목록")
            dir_input = input("특정 디렉토리만 보시겠습니까? (엔터: 전체): ").strip()
            directory_path = dir_input if dir_input else None
            converter.list_backup_files(directory_path)
        
        elif choice == '9':
            print("\n🗑️  백업 파일 제거")
            print("1. 특정 파일의 백업 제거")
            print("2. 디렉토리 내 모든 백업 제거")
            print("3. 전체 백업 제거")
            
            remove_choice = input("선택하세요 (1-3): ").strip()
            
            if remove_choice == '1':
                file_path = input("백업을 제거할 파일 경로를 입력하세요: ").strip()
                converter.remove_backup_files(target_file=file_path)
            elif remove_choice == '2':
                dir_path = input("백업을 제거할 디렉토리 경로를 입력하세요: ").strip()
                converter.remove_backup_files(directory_path=dir_path)
            elif remove_choice == '3':
                confirm = input("⚠️  모든 백업 파일을 제거하시겠습니까? (y/N): ").lower()
                if confirm == 'y':
                    converter.remove_backup_files(remove_all=True)
                else:
                    print("제거를 취소했습니다.")
            else:
                print("잘못된 선택입니다.")
        
        elif choice == '10':
            print("\n🧹 백업 파일 정리 (오래된 백업)")
            dir_input = input("정리할 디렉토리 (엔터: 전체): ").strip()
            directory_path = dir_input if dir_input else None
            
            days_input = input("몇 일 이전 백업을 삭제하시겠습니까? (기본값: 30): ").strip()
            try:
                older_than_days = int(days_input) if days_input else 30
            except ValueError:
                older_than_days = 30
                print("잘못된 입력입니다. 기본값 30일을 사용합니다.")
            
            converter.cleanup_backup_files(directory_path, older_than_days)
        
        elif choice == '11':
            print("\n🔍 전체 백업 파일 정리")
            print("시스템 전체에서 .backup 파일을 검색하여 정리합니다.")
            confirm = input("계속하시겠습니까? (y/N): ").lower()
            if confirm == 'y':
                converter.cleanup_all_backup_files()
            else:
                print("정리를 취소했습니다.")
        
        elif choice == '12':
            print("\n📄 로그 파일 보기")
            log_files = list(converter.log_dir.glob("*.log"))
            
            if not log_files:
                print("로그 파일이 없습니다.")
            else:
                print(f"로그 파일 목록 ({converter.log_dir}):")
                for i, log_file in enumerate(sorted(log_files), 1):
                    size = log_file.stat().st_size
                    modified = datetime.fromtimestamp(log_file.stat().st_mtime)
                    print(f"{i:2d}. {log_file.name} ({size:,} bytes, {modified.strftime('%Y-%m-%d %H:%M')})")
                
                try:
                    choice_num = int(input("\n보고 싶은 로그 번호 (0: 최신): "))
                    if choice_num == 0:
                        selected_log = max(log_files, key=lambda f: f.stat().st_mtime)
                    else:
                        selected_log = sorted(log_files)[choice_num - 1]
                    
                    lines_input = input("마지막 몇 줄을 보시겠습니까? (기본값: 50): ").strip()
                    lines = int(lines_input) if lines_input else 50
                    
                    print(f"\n{'='*60}")
                    print(f"📄 {selected_log.name} (마지막 {lines}줄)")
                    print(f"{'='*60}")
                    
                    with open(selected_log, 'r', encoding='utf-8') as f:
                        all_lines = f.readlines()
                        for line in all_lines[-lines:]:
                            print(line.rstrip())
                            
                except (ValueError, IndexError):
                    print("잘못된 선택입니다.")
                except Exception as e:
                    print(f"로그 읽기 오류: {e}")
                
        elif choice == '13':
            print("프로그램을 종료합니다.")
            converter.logger.info("프로그램 종료")
            break
            
        else:
            print("잘못된 선택입니다. 다시 입력해주세요.")


# 성능 테스트를 위한 추가 유틸리티
def benchmark_conversion(directory_path: str, file_extension: str = ".txt") -> None:
    """
    변환 성능을 벤치마킹합니다.
    """
    converter = EncodingConverter()
    directory = Path(directory_path)
    
    if not directory.exists():
        print(f"디렉토리를 찾을 수 없습니다: {directory_path}")
        return
    
    files = list(directory.rglob(f"*{file_extension}"))
    if not files:
        print(f"{file_extension} 파일을 찾을 수 없습니다.")
        return
    
    print(f"🧪 성능 벤치마크 시작 ({len(files)}개 파일)")
    print(f"{'='*60}")
    
    # 순차 처리 테스트
    print("🔄 순차 처리 테스트...")
    start_time = time.time()
    results_seq = converter._batch_convert_sequential(files[:min(10, len(files))], directory, True)
    seq_time = time.time() - start_time
    
    # 병렬 처리 테스트
    print("⚡ 병렬 처리 테스트...")
    start_time = time.time()
    results_par = converter._batch_convert_parallel(files[:min(10, len(files))], True)
    par_time = time.time() - start_time
    
    print(f"\n📊 벤치마크 결과:")
    print(f"순차 처리: {seq_time:.2f}초")
    print(f"병렬 처리: {par_time:.2f}초")
    if par_time > 0:
        speedup = seq_time / par_time
        print(f"🚀 속도 향상: {speedup:.1f}배")


# CLI 지원을 위한 추가 함수
def parse_cli_args():
    """CLI 인수 파싱 (향후 확장용)"""
    import sys
    if len(sys.argv) > 1:
        if sys.argv[1] == '--benchmark':
            if len(sys.argv) > 2:
                benchmark_conversion(sys.argv[2])
            else:
                print("사용법: python script.py --benchmark <directory_path>")
            return True
    return False


# 사용 예시
if __name__ == "__main__":
    # 필요한 패키지 설치 안내
    try:
        import chardet
    except ImportError:
        print("chardet 패키지가 필요합니다.")
        print("다음 명령어로 설치해주세요: pip install chardet")
        exit(1)
    
    # CLI 인수 확인
    if not parse_cli_args():
        main()
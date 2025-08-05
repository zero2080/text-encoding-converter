import chardet
import os
import shutil
from pathlib import Path
from typing import Optional, Tuple

class EncodingConverter:
    """텍스트 파일의 인코딩을 확인하고 UTF-8로 변환하는 클래스"""
    
    def __init__(self):
        self.supported_encodings = [
            'utf-8', 'cp949', 'euc-kr', 'latin-1', 'ascii',
            'utf-16', 'utf-32', 'gb2312', 'big5', 'shift_jis'
        ]
    
    def detect_encoding(self, file_path: str) -> Tuple[Optional[str], float]:
        """
        파일의 인코딩을 감지합니다.
        
        Args:
            file_path (str): 확인할 파일 경로
            
        Returns:
            Tuple[Optional[str], float]: (인코딩명, 신뢰도)
        """
        try:
            with open(file_path, 'rb') as file:
                # 파일 크기가 클 경우 일부만 읽어서 감지
                raw_data = file.read(10000)  # 처음 10KB만 읽기
                
            result = chardet.detect(raw_data)
            encoding = result.get('encoding')
            confidence = result.get('confidence', 0.0)
            
            print(f"감지된 인코딩: {encoding}")
            print(f"신뢰도: {confidence:.2%}")
            
            return encoding, confidence
            
        except Exception as e:
            print(f"인코딩 감지 중 오류 발생: {e}")
            return None, 0.0
    
    def is_utf8(self, file_path: str) -> bool:
        """
        파일이 이미 UTF-8인지 확인합니다.
        
        Args:
            file_path (str): 확인할 파일 경로
            
        Returns:
            bool: UTF-8 여부
        """
        try:
            with open(file_path, 'r', encoding='utf-8') as file:
                file.read()
            return True
        except UnicodeDecodeError:
            return False
        except Exception as e:
            print(f"UTF-8 확인 중 오류 발생: {e}")
            return False
    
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
        if not os.path.exists(input_path):
            print(f"파일을 찾을 수 없습니다: {input_path}")
            return False
        
        # 이미 UTF-8인지 확인
        if self.is_utf8(input_path):
            print("파일이 이미 UTF-8 인코딩입니다.")
            return True
        
        # 인코딩 감지
        detected_encoding, confidence = self.detect_encoding(input_path)
        
        if not detected_encoding:
            print("인코딩을 감지할 수 없습니다.")
            return False
        
        # 강제 변환이 아닐 때만 신뢰도 확인
        if not force_convert and confidence < 0.7:
            print(f"⚠️  인코딩 감지 신뢰도가 낮습니다 ({confidence:.2%}). 계속 진행하시겠습니까?")
            user_input = input("y/N: ").lower()
            if user_input != 'y':
                print("변환을 취소했습니다.")
                return False
        elif force_convert and confidence < 0.7:
            print(f"🚀 강제 변환 모드: 신뢰도 {confidence:.2%}이지만 변환을 진행합니다.")
        
        try:
            # 원본 파일 읽기
            with open(input_path, 'r', encoding=detected_encoding, errors='replace') as file:
                content = file.read()
            
            # 출력 경로 설정
            if output_path is None:
                output_path = input_path
                
            # 백업 생성
            if backup and output_path == input_path:
                backup_path = f"{input_path}.backup"
                shutil.copy2(input_path, backup_path)
                print(f"백업 파일 생성: {backup_path}")
            
            # UTF-8로 저장
            with open(output_path, 'w', encoding='utf-8', newline='') as file:
                file.write(content)
            
            print(f"✅ UTF-8 변환 완료: {output_path}")
            print(f"원본 인코딩: {detected_encoding} → UTF-8")
            
            return True
            
        except Exception as e:
            print(f"❌ 변환 중 오류 발생: {e}")
            return False
    
    def batch_convert(self, directory_path: str, file_extension: str = ".txt", 
                     recursive: bool = False, max_depth: int = 10, 
                     force_convert: bool = False) -> None:
        """
        디렉토리 내의 모든 텍스트 파일을 UTF-8로 일괄 변환합니다.
        
        Args:
            directory_path (str): 변환할 디렉토리 경로
            file_extension (str): 변환할 파일 확장자
            recursive (bool): 하위 디렉토리까지 재귀 탐색 여부
            max_depth (int): 최대 탐색 깊이 (재귀 시에만 적용)
            force_convert (bool): 신뢰도와 상관없이 강제 변환 여부
        """
        directory = Path(directory_path)
        
        if not directory.exists():
            print(f"디렉토리를 찾을 수 없습니다: {directory_path}")
            return
        
        # 파일 검색 (재귀 또는 비재귀)
        if recursive:
            print(f"하위 디렉토리까지 재귀 탐색 중... (최대 깊이: {max_depth})")
            files = self._find_files_recursive(directory, file_extension, max_depth)
        else:
            print("현재 디렉토리에서만 파일 검색 중...")
            files = list(directory.glob(f"*{file_extension}"))
        
        if not files:
            search_scope = "하위 디렉토리를 포함하여" if recursive else "현재 디렉토리에서"
            print(f"{search_scope} {file_extension} 파일을 찾을 수 없습니다.")
            return
        
        # 파일 목록 및 디렉토리 구조 표시
        self._display_file_structure(files, directory, recursive)
        
        # 변환 모드 표시
        mode_text = "🚀 강제 변환 모드" if force_convert else "🔍 일반 변환 모드"
        print(f"\n{mode_text}")
        if force_convert:
            print("※ 인코딩 신뢰도와 상관없이 모든 파일을 변환합니다.")
        
        # 사용자 확인
        print(f"\n총 {len(files)}개의 파일을 변환하시겠습니까?")
        user_input = input("y/N: ").lower()
        if user_input != 'y':
            print("변환을 취소했습니다.")
            return
        
        # 일괄 변환 실행
        success_count = 0
        failed_files = []
        
        for i, file_path in enumerate(files, 1):
            relative_path = file_path.relative_to(directory)
            print(f"\n[{i}/{len(files)}] 처리 중: {relative_path}")
            
            if self.convert_to_utf8(str(file_path), force_convert=force_convert):
                success_count += 1
            else:
                failed_files.append(str(relative_path))
        
        # 결과 요약
        print(f"\n{'='*50}")
        print(f"일괄 변환 완료!")
        print(f"성공: {success_count}개")
        print(f"실패: {len(failed_files)}개")
        print(f"전체: {len(files)}개")
        
        if failed_files:
            print(f"\n실패한 파일들:")
            for failed_file in failed_files:
                print(f"  - {failed_file}")
    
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


def main():
    """메인 실행 함수"""
    converter = EncodingConverter()
    
    while True:
        print("\n=== 텍스트 파일 인코딩 변환기 ===")
        print("1. 단일 파일 변환")
        print("2. 디렉토리 일괄 변환 (현재 디렉토리만)")
        print("3. 디렉토리 재귀 변환 (하위 디렉토리 포함)")
        print("4. 인코딩만 확인")
        print("5. 디렉토리 통계 보기")
        print("6. 종료")
        
        choice = input("\n선택하세요 (1-6): ").strip()
        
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
            
            converter.batch_convert(dir_path, extension, recursive=False, force_convert=force_convert)
            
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
            
            converter.batch_convert(dir_path, extension, recursive=True, max_depth=max_depth, force_convert=force_convert)
            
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
                        converter.batch_convert(dir_path, extension, recursive=True, force_convert=force_convert)
                
        elif choice == '6':
            print("프로그램을 종료합니다.")
            break
            
        else:
            print("잘못된 선택입니다. 다시 입력해주세요.")


# 사용 예시
if __name__ == "__main__":
    # 필요한 패키지 설치 안내
    try:
        import chardet
    except ImportError:
        print("chardet 패키지가 필요합니다.")
        print("다음 명령어로 설치해주세요: pip install chardet")
        exit(1)
    
    main()
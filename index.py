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
                       backup: bool = True) -> bool:
        """
        파일을 UTF-8 인코딩으로 변환합니다.
        
        Args:
            input_path (str): 변환할 파일 경로
            output_path (Optional[str]): 출력 파일 경로 (None이면 원본 파일 덮어쓰기)
            backup (bool): 원본 파일 백업 여부
            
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
        
        if confidence < 0.7:
            print(f"인코딩 감지 신뢰도가 낮습니다 ({confidence:.2%}). 계속 진행하시겠습니까?")
            user_input = input("y/N: ").lower()
            if user_input != 'y':
                print("변환을 취소했습니다.")
                return False
        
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
            
            print(f"UTF-8 변환 완료: {output_path}")
            print(f"원본 인코딩: {detected_encoding} → UTF-8")
            
            return True
            
        except Exception as e:
            print(f"변환 중 오류 발생: {e}")
            return False
    
    def batch_convert(self, directory_path: str, file_extension: str = ".txt") -> None:
        """
        디렉토리 내의 모든 텍스트 파일을 UTF-8로 일괄 변환합니다.
        
        Args:
            directory_path (str): 변환할 디렉토리 경로
            file_extension (str): 변환할 파일 확장자
        """
        directory = Path(directory_path)
        
        if not directory.exists():
            print(f"디렉토리를 찾을 수 없습니다: {directory_path}")
            return
        
        files = list(directory.glob(f"*{file_extension}"))
        
        if not files:
            print(f"{file_extension} 파일을 찾을 수 없습니다.")
            return
        
        print(f"총 {len(files)}개의 파일을 찾았습니다.")
        
        success_count = 0
        for file_path in files:
            print(f"\n처리 중: {file_path.name}")
            if self.convert_to_utf8(str(file_path)):
                success_count += 1
        
        print(f"\n일괄 변환 완료: {success_count}/{len(files)} 파일 성공")


def main():
    """메인 실행 함수"""
    converter = EncodingConverter()
    
    while True:
        print("\n=== 텍스트 파일 인코딩 변환기 ===")
        print("1. 단일 파일 변환")
        print("2. 디렉토리 일괄 변환")
        print("3. 인코딩만 확인")
        print("4. 종료")
        
        choice = input("\n선택하세요 (1-4): ").strip()
        
        if choice == '1':
            file_path = input("파일 경로를 입력하세요: ").strip()
            converter.convert_to_utf8(file_path)
            
        elif choice == '2':
            dir_path = input("디렉토리 경로를 입력하세요: ").strip()
            extension = input("파일 확장자를 입력하세요 (기본값: .txt): ").strip()
            if not extension:
                extension = ".txt"
            converter.batch_convert(dir_path, extension)
            
        elif choice == '3':
            file_path = input("파일 경로를 입력하세요: ").strip()
            if os.path.exists(file_path):
                converter.detect_encoding(file_path)
                if converter.is_utf8(file_path):
                    print("이 파일은 UTF-8 인코딩입니다.")
                else:
                    print("이 파일은 UTF-8 인코딩이 아닙니다.")
            else:
                print("파일을 찾을 수 없습니다.")
                
        elif choice == '4':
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
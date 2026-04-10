import psycopg2
import os
from dotenv import load_dotenv

def run_migration():
    load_dotenv()
    db_url = os.getenv("DATABASE_URL")
    
    if not db_url:
        print("❌ Lỗi: Không tìm thấy DATABASE_URL trong file .env")
        return

    print("🚀 Đang bắt đầu migrate dữ liệu lên Neon DB...")
    
    try:
        # Kết nối tới database
        conn = psycopg2.connect(db_url)
        conn.autocommit = True # Tự động commit sau mỗi lệnh
        cur = conn.cursor()

        # Đọc nội dung file schema.sql
        with open('schema.sql', 'r', encoding='utf-8') as f:
            sql_script = f.read()

        # Thực thi script
        cur.execute(sql_script)
        
        print("✅ Chúc mừng Đạt! Migrate thành công. Bảng 'dances' đã sẵn sàng.")
        
        cur.close()
        conn.close()

    except Exception as e:
        print(f"❌ Có lỗi xảy ra: {e}")

if __name__ == "__main__":
    run_migration()
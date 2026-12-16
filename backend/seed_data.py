import math
import random
from datetime import date, timedelta
from backend.database import get_db

CATEGORIES = [
    (101, "my-pham-cham-soc-da", "Sắc Đẹp & Chăm Sóc Da", "💄", "Kem chống nắng, serum, sữa rửa mặt, tẩy trang"),
    (102, "gia-dung-doi-song", "Nhà Cửa & Gia Dụng", "🏠", "Nồi chiên không dầu, máy hút bụi, máy sấy tóc, bình giữ nhiệt"),
    (103, "thoi-trang-nu", "Thời Trang Nữ", "👗", "Áo thun baby tee, quần ống rộng, chân váy, áo khoác chống nắng"),
    (104, "dien-tu-phu-kien", "Điện Tử & Phụ Kiện", "🎧", "Tai nghe Bluetooth, sạc dự phòng, chuột không dây, bàn phím cơ"),
    (105, "cham-soc-ca-nhan-suc-khoe", "Sức Khỏe & Cá Nhân", "🌿", "Bàn chải điện, tăm nước, thực phẩm bổ sung, máy massage cổ"),
]

SHOPS = [
    (200101, "La Roche-Posay Chính Hãng", 1, 4.9, "TP. Hồ Chí Minh"),
    (200102, "Cocoon Vietnam Official", 1, 4.9, "TP. Hồ Chí Minh"),
    (200103, "L'Oreal Paris Official Store", 1, 4.9, "Bình Dương"),
    (200104, "Skin1004 Vietnam Mall", 1, 4.9, "Hà Nội"),
    (200201, "Gaabor Official Store", 1, 4.8, "TP. Hồ Chí Minh"),
    (200202, "Simplus Gia Dụng Thông Minh", 1, 4.8, "Bắc Ninh"),
    (200203, "LocknLock Official Store", 1, 4.9, "Đồng Nai"),
    (200301, "Lovito Official Store", 1, 4.8, "Quốc Tế"),
    (200302, "GUMAC Official", 1, 4.9, "TP. Hồ Chí Minh"),
    (200303, "Cardina Thời Trang Chống Nắng", 1, 4.9, "Hà Nội"),
    (200401, "Baseus Official Mall", 1, 4.9, "TP. Hồ Chí Minh"),
    (200402, "Anker Flagship Store", 1, 4.9, "TP. Hồ Chí Minh"),
    (200403, "SoundPEATS Vietnam", 1, 4.8, "Hà Nội"),
    (200501, "Brushie Official Store", 1, 4.9, "Hà Nội"),
    (200502, "Halio Sonic Official", 1, 4.9, "TP. Hồ Chí Minh"),
]

# (item_id, shop_id, category_id, name, price, orig_price, comm_rate, total_sold, base_daily_sold, trend_slope, rating, reviews, tags)
PRODUCTS = [
    # Mỹ phẩm - Kem chống nắng & Tẩy trang & Serum (several similar pairs for similarity engine!)
    (310001, 200101, 101, "Kem Chống Nắng La Roche-Posay Anthelios UV Mune 400 Kiềm Dầu Cho Da Dầu Mụn SPF50+ 50ml", 415000, 560000, 9.5, 84200, 290, 1.18, 4.9, 26400, "kem chống nắng,kiềm dầu,da dầu mụn,spf50,chăm sóc da mặt"),
    (310002, 200104, 101, "Kem Chống Nắng Rau Má Skin1004 Madagascar Centella Air-Fit Suncream Plus SPF50+ Kiềm Dầu Dịu Nhẹ 50ml", 265000, 385000, 11.0, 63500, 240, 1.25, 4.9, 19800, "kem chống nắng,kiềm dầu,da nhạy cảm,rau má,spf50,chăm sóc da mặt"),
    (310003, 200102, 101, "Sữa Chống Nắng Bí Đao Cocoon Winter Melon Sun Fluid SPF50+ PA++++ Kiềm Dầu Da Mụn 50ml", 295000, 395000, 12.5, 49100, 215, 1.32, 4.9, 14200, "kem chống nắng,sữa chống nắng,bí đao,kiềm dầu,da dầu mụn,spf50"),
    (310004, 200103, 101, "Nước Tẩy Trang L'Oreal Paris Micellar Water 3-in-1 Làm Sạch Sâu Cho Da Dầu Nhạy Cảm 400ml", 169000, 239000, 8.5, 195000, 520, 1.08, 4.9, 64500, "nước tẩy trang,làm sạch sâu,micellar water,da dầu,da nhạy cảm"),
    (310005, 200102, 101, "Nước Tẩy Trang Bí Đao Cocoon Làm Sạch Dịu Nhẹ Giảm Dầu Cho Da Dầu Mụn 500ml", 245000, 295000, 12.0, 72400, 260, 1.15, 4.9, 22100, "nước tẩy trang,bí đao,làm sạch dịu nhẹ,da dầu mụn"),
    (310006, 200104, 101, "Tinh Chất Rau Má Skin1004 Madagascar Centella Ampoule Phục Hồi Làm Dịu Da Mụn 100ml", 319000, 460000, 11.5, 58300, 195, 1.12, 4.9, 18900, "serum,tinh chất,rau má,phục hồi da,làm dịu da mụn"),

    # Gia dụng & Đời sống
    (320001, 200201, 102, "Nồi Chiên Không Dầu Gaabor 5L Công Suất 1400W Khay Chống Dính Cửa Kính Quan Sát", 589000, 990000, 10.0, 46800, 175, 1.22, 4.8, 13400, "nồi chiên không dầu,nhà bếp,chiên nướng,5 lít,chống dính"),
    (320002, 200202, 102, "Nồi Chiên Không Dầu Simplus 5.5L Cảm Ứng Điện Tử Khay Nướng Chống Dính 1500W", 649000, 1090000, 11.5, 34200, 150, 1.28, 4.8, 9700, "nồi chiên không dầu,nhà bếp,cảm ứng,5.5 lít,chiên nướng"),
    (320003, 200201, 102, "Máy Hút Bụi Cầm Tay Có Dây Gaabor Lực Hút Mạnh 16000Pa Lọc Bụi Mịn HEPA Nhỏ Gọn", 339000, 599000, 10.5, 81400, 310, 1.14, 4.8, 24100, "máy hút bụi,hút bụi cầm tay,lọc hepa,vệ sinh nhà cửa"),
    (320004, 200202, 102, "Máy Sấy Tóc Ion Âm Simplus Tốc Độ Cao 1600W Chế Độ Sấy Mát Bảo Vệ Tóc Gấp Gọn", 279000, 450000, 12.0, 53900, 230, 1.30, 4.9, 15800, "máy sấy tóc,ion âm,sấy mát,chăm sóc tóc,gấp gọn"),
    (320005, 200203, 102, "Bình Giữ Nhiệt LocknLock Energetic One-Touch Inox 316 Dung Tích 550ml Giữ Đá 24H", 345000, 520000, 9.0, 67200, 210, 1.10, 4.9, 21300, "bình giữ nhiệt,ly giữ nhiệt,inox 316,550ml,locknlock"),

    # Thời trang Nữ
    (330001, 200303, 103, "Áo Khoác Chống Nắng Nữ Cardina Vải Lạnh AirCool 2 Lớp Chống Tia UV UPF50+ Thoáng Mát", 359000, 550000, 14.0, 92100, 380, 1.35, 4.9, 28600, "áo chống nắng,áo khoác nữ,vải lạnh,upf50,chống tia uv"),
    (330002, 200301, 103, "Áo Khoác Chống Nắng Nữ Lovito Dáng Rộng Có Mũ Kéo Khóa Chống UV Vải Thun Lạnh Mỏng Nhẹ", 189000, 290000, 13.5, 54300, 255, 1.24, 4.8, 15100, "áo chống nắng,áo khoác nữ,vải thun lạnh,chống uv,có mũ"),
    (330003, 200302, 103, "Quần Ống Rộng Nữ GUMAC Lưng Cao Hack Dáng Vải Tuyết Mưa Mềm Mịn Công Sở", 275000, 425000, 15.0, 41800, 165, 1.16, 4.9, 12400, "quần ống rộng,quần tây nữ,lưng cao,thời trang công sở"),
    (330004, 200301, 103, "Quần Jeans Ống Rộng Nữ Lovito Lưng Cao Phong Cách Hàn Quốc Denim Mềm Dễ Phối Đồ", 239000, 360000, 13.0, 68700, 275, 1.19, 4.8, 19200, "quần ống rộng,quần jeans nữ,lưng cao,denim,hàn quốc"),

    # Điện tử & Phụ kiện
    (340001, 200401, 104, "Tai Nghe Bluetooth Không Dây Baseus Bowie E16 TWS Pin 30 Giờ Kháng Nước IPX4 Âm Bass Mạnh", 249000, 450000, 9.5, 112000, 390, 1.21, 4.9, 34200, "tai nghe bluetooth,tai nghe không dây,tws,baseus,pin trâu"),
    (340002, 200403, 104, "Tai Nghe Bluetooth SoundPEATS Free2 Classic TWS Chống Ồn Đàm Thoại Pin 30H Âm Thanh Hi-Fi", 389000, 650000, 10.5, 48900, 185, 1.17, 4.9, 15400, "tai nghe bluetooth,tai nghe không dây,tws,chống ồn,soundpeats"),
    (340003, 200401, 104, "Pin Sạc Dự Phòng Baseus Bipow 20000mAh Sạc Nhanh PD 20W Màn Hình LED Cho iPhone Samsung", 379000, 620000, 9.0, 96500, 340, 1.26, 4.9, 29800, "sạc dự phòng,pin dự phòng,20000mah,sạc nhanh 20w,pd"),
    (340004, 200402, 104, "Pin Sạc Dự Phòng Anker Zolo 10000mAh / 20000mAh Sạc Nhanh 30W Tích Hợp Cáp Type-C & Lightning", 590000, 890000, 8.5, 43100, 210, 1.38, 4.9, 14100, "sạc dự phòng,pin dự phòng,20000mah,sạc nhanh 30w,tích hợp cáp"),

    # Sức khỏe & Chăm sóc cá nhân
    (350001, 200501, 105, "Bàn Chải Điện Brushie Sóng Âm Sonic 5 Chế Độ Làm Trắng Răng Chống Nước IPX7 Tặng 4 Đầu Chải", 399000, 650000, 14.5, 61200, 235, 1.27, 4.9, 18700, "bàn chải điện,sóng âm sonic,chăm sóc răng miệng,làm trắng răng"),
    (350002, 200502, 105, "Bàn Chải Điện Halio Sonic Whitening Pro Sóng Âm 31000 Nhịp/Phút Chống Nước IPX7 Cho Răng Nhạy Cảm", 680000, 950000, 13.0, 38400, 145, 1.15, 4.9, 11600, "bàn chải điện,sóng âm sonic,chăm sóc răng miệng,halio"),
    (350003, 200501, 105, "Máy Tăm Nước Cầm Tay Brushie Bình Nước 280ml 4 Chế Độ Làm Sạch Kẽ Răng Niềng Răng IPX7", 459000, 750000, 14.5, 44700, 190, 1.29, 4.9, 13900, "máy tăm nước,tăm nước cầm tay,chăm sóc răng miệng,niềng răng"),
]

KOLS = [
    ("Hà Linh Official", "@halinhofficial", "YouTube", 2150000, "Sắc Đẹp & Chăm Sóc Da", "https://www.youtube.com/@halinhofficial", "#e11d48"),
    ("Call Me Duy", "@callmeduy", "YouTube", 640000, "Sắc Đẹp & Chăm Sóc Da", "https://www.youtube.com/@callmeduy", "#ec4899"),
    ("Góc Của Rư", "@goccuaru", "YouTube", 720000, "Sắc Đẹp & Chăm Sóc Da", "https://www.youtube.com/@goccuaru", "#f43f5e"),
    ("Luna Đào Official", "@lunadao", "TikTok", 1450000, "Sắc Đẹp & Chăm Sóc Da", "https://www.tiktok.com/@lunadao", "#db2777"),
    ("Kiên Review", "@kienreview90", "TikTok", 2400000, "Nhà Cửa & Gia Dụng", "https://www.tiktok.com/@kienreview90", "#ea580c"),
    ("Chú Tùng Ham Vui", "@chutunghamvui", "YouTube", 510000, "Nhà Cửa & Gia Dụng", "https://www.youtube.com/@chutunghamvui", "#d97706"),
    ("Nhà Của Mỡ", "@nhacuamo", "TikTok", 830000, "Nhà Cửa & Gia Dụng", "https://www.tiktok.com/@nhacuamo", "#f59e0b"),
    ("Châu Muối", "@chaumuoi", "YouTube", 480000, "Sắc Đẹp & Gia Dụng", "https://www.youtube.com/@chaumuoi", "#10b981"),
    ("Vật Vờ Studio", "@vatvostudio", "YouTube", 2380000, "Điện Tử & Phụ Kiện", "https://www.youtube.com/@vatvostudio", "#2563eb"),
    ("Duy Thẩm", "@duytham", "YouTube", 2100000, "Điện Tử & Phụ Kiện", "https://www.youtube.com/@duytham", "#1d4ed8"),
    ("Khôi Ngọng", "@khoingong", "YouTube", 960000, "Điện Tử & Phụ Kiện", "https://www.youtube.com/@khoingong", "#3b82f6"),
    ("Phối Đồ Cùng Nhi", "@phoidocungnhi", "TikTok", 670000, "Thời Trang Nữ", "https://www.tiktok.com/@phoidocungnhi", "#8b5cf6"),
    ("Mẫn Tiên", "@mantien", "Instagram", 950000, "Thời Trang Nữ", "https://www.instagram.com/mantien", "#a855f7"),
    ("Bác Sĩ Hiếu Skincare", "@bacsihieu", "YouTube", 890000, "Sức Khỏe & Chăm Sóc Da", "https://www.youtube.com/@bacsihieu", "#059669"),
    ("Nha Khoa Thực Chiến", "@nhakhoathucchien", "TikTok", 410000, "Sức Khỏe & Cá Nhân", "https://www.tiktok.com/@nhakhoathucchien", "#0d9488"),
]

# Mapping KOL handle -> list of (item_id, content_title, views, likes, clicks, days_ago)
KOL_PROMO_SEED = [
    ("@halinhofficial", 310001, "Top 5 Kem Chống Nắng Kiềm Dầu Đỉnh Nhất Mùa Hè Không Vón Cục", 685000, 34200, 19800, 18),
    ("@callmeduy", 310001, "So Sánh Chi Tiết KCN La Roche-Posay UV Mune 400 vs Bản Cũ", 210000, 11400, 6200, 12),
    ("@bacsihieu", 310001, "Da Dầu Mụn Nên Chọn Kem Chống Nắng Nào Không Bí Da?", 340000, 16900, 8900, 7),
    ("@goccuaru", 310001, "Chấm Điểm 10 Kem Chống Nắng Bán Chạy Nhất Shopee Mall", 295000, 14200, 7400, 4),

    ("@halinhofficial", 310002, "Review KCN Skin1004 Rau Má Cho Da Nhạy Cảm Học Sinh Sinh Viên", 520000, 27800, 15300, 15),
    ("@goccuaru", 310002, "Chấm Điểm 10 Kem Chống Nắng Bán Chạy Nhất Shopee Mall", 295000, 14200, 6800, 4),
    ("@lunadao", 310002, "Routine Chống Nắng Nâng Tone Nhẹ Nhàng Không Cần Kem Nền", 410000, 22100, 9100, 9),

    ("@chaumuoi", 310003, "1 Tuần Dùng Thử Sữa Chống Nắng Bí Đao Cocoon Thuần Chay", 315000, 18400, 9700, 11),
    ("@callmeduy", 310003, "Local Brand Việt Nam Giờ Làm Kem Chống Nắng Tốt Tới Mức Nào?", 265000, 15100, 8100, 6),
    ("@halinhofficial", 310003, "Tổng Hợp Đồ Skincare Cocoon Đáng Mua & Không Đáng Mua", 790000, 41200, 22400, 21),

    ("@halinhofficial", 310004, "Tẩy Trang L'Oreal Nắp Xanh Đậm vs Xanh Nhạt Khác Gì Nhau?", 940000, 48000, 31000, 24),
    ("@lunadao", 310004, "Double Cleansing Sạch Sâu Mà Không Khô Da Giá Dưới 200k", 360000, 17500, 8800, 10),
    ("@chaumuoi", 310005, "Review Tẩy Trang Bí Đao Cocoon Chai 500ml Siêu Tiết Kiệm", 240000, 12900, 6400, 13),
    ("@bacsihieu", 310006, "Serum Rau Má Skin1004 Có Thực Sự Phục Hồi Da Mụn?", 275000, 13400, 5900, 16),

    ("@kienreview90", 320001, "Test Nồi Chiên Không Dầu Gaabor 5L Giá Hơn 500k Nướng Gà Nguyên Con", 1120000, 59000, 27400, 14),
    ("@nhacuamo", 320001, "Unbox Đồ Bếp Cho Sinh Viên Ở Trọ Đáng Tiền Nhất Shopee", 480000, 24300, 11200, 8),
    ("@chutunghamvui", 320001, "So Sánh 3 Nồi Chiên Không Dầu Tầm Giá Dưới 700k Bán Chạy Nhất", 330000, 16100, 7800, 5),

    ("@chutunghamvui", 320002, "So Sánh 3 Nồi Chiên Không Dầu Tầm Giá Dưới 700k Bán Chạy Nhất", 330000, 16100, 8200, 5),
    ("@nhacuamo", 320002, "Nấu 5 Món Ăn Healthy Bằng Nồi Chiên Simplus Cảm Ứng", 395000, 20400, 9400, 3),

    ("@kienreview90", 320003, "Máy Hút Bụi Cầm Tay 300k Hút Lông Mèo Trên Sofa Có Sạch Không?", 870000, 44200, 21500, 19),
    ("@nhacuamo", 320004, "Máy Sấy Tóc Ion Âm Giá Hạt Dẻ Giúp Tóc Đỡ Xơ Rối Hẳn", 530000, 28900, 14600, 9),
    ("@chaumuoi", 320005, "Bộ Sưu Tập Bình Giữ Nhiệt Đi Làm Đi Tập Xinh Và Giữ Đá Lâu Nhất", 310000, 15800, 7300, 12),

    ("@phoidocungnhi", 330001, "Test Chỉ Số UV Thực Tế Của 5 Áo Chống Nắng Hot Nhất Shopee", 780000, 39400, 24600, 6),
    ("@mantien", 330001, "Vật Bất Ly Thân Mùa Nắng Nóng: Áo Khoác Lạnh Cardina UPF50+", 420000, 21800, 11500, 11),
    ("@halinhofficial", 330001, "Đo Máy Test Tia UV Hàng Loạt Áo Chống Nắng Trên Thị Trường!", 1350000, 72000, 38900, 17),

    ("@phoidocungnhi", 330002, "Haul Đồ Chống Nắng Giá Học Sinh Dưới 200k Mặc Vẫn Xinh", 360000, 18900, 9800, 8),
    ("@phoidocungnhi", 330003, "3 Mẫu Quần Ống Rộng Công Sở Che Khuyết Điểm Chân Cong Cực Đỉnh", 445000, 23100, 10400, 14),
    ("@mantien", 330004, "7 Ngày Phối Đồ Với Quần Jeans Ống Rộng Lưng Cao Lovito", 510000, 26700, 12800, 7),

    ("@vatvostudio", 340001, "Top Tai Nghe Không Dây Giá Rẻ Dưới 300K Đáng Mua Nhất Trên Shopee", 640000, 31500, 18700, 15),
    ("@duytham", 340001, "Thử Mua Tai Nghe Bluetooth 200k Hơn 100 Nghìn Lượt Bán Và Cái Kết!", 920000, 51200, 26400, 9),
    ("@khoingong", 340002, "Đánh Giá SoundPEATS Free2 Classic: Chất Âm Vượt Tầm Giá 400K", 280000, 13600, 7200, 11),

    ("@vatvostudio", 340003, "Đo Dung Lượng Thực 5 Cục Sạc Dự Phòng 20.000mAh Bán Chạy Nhất", 810000, 42000, 23100, 13),
    ("@khoingong", 340003, "Phụ Kiện Đi Du Lịch Không Thể Thiếu Dưới 400K", 310000, 15200, 7900, 6),
    ("@vatvostudio", 340004, "Review Anker Zolo 30W Có Sẵn Cáp: Gọn Như Này Khỏi Lo Quên Dây!", 590000, 29400, 16800, 4),
    ("@duytham", 340004, "Combo Phụ Kiện Sạc Nhanh Cho iPhone Đáng Xuống Tiền Nhất Năm Nay", 740000, 38100, 19500, 2),

    ("@nhakhoathucchien", 350001, "Bác Sĩ Nha Khoa Review Bàn Chải Điện Brushie & Halio: Nên Mua Loại Nào?", 490000, 25400, 14200, 10),
    ("@halinhofficial", 350001, "Review Thẳng Thắn Bàn Chải Điện & Máy Tăm Nước Sau 6 Tháng Sử Dụng", 670000, 33800, 17900, 20),
    ("@nhakhoathucchien", 350002, "Bác Sĩ Nha Khoa Review Bàn Chải Điện Brushie & Halio: Nên Mua Loại Nào?", 490000, 25400, 11800, 10),
    ("@nhakhoathucchien", 350003, "Niềng Răng Dùng Máy Tăm Nước Sao Cho Không Tụt Lợi?", 380000, 19600, 11300, 5),
    ("@chaumuoi", 350003, "Chăm Sóc Răng Miệng Tại Nhà Sạch Như Đi Nha Khoa Với Tăm Nước", 265000, 14100, 6900, 12),
]


def seed_if_empty() -> bool:
    """Seeds initial Shopee dataset, 30-day snapshots, and KOL promotions if database is empty."""
    with get_db() as conn:
        count = conn.execute("SELECT COUNT(*) AS cnt FROM products").fetchone()["cnt"]
        if count > 0:
            return False

        for cat in CATEGORIES:
            conn.execute(
                "INSERT INTO categories (id, slug, name, icon, description) VALUES (?, ?, ?, ?, ?)",
                cat,
            )

        for shop_id, name, is_mall, rating, loc in SHOPS:
            conn.execute(
                "INSERT INTO shops (shop_id, name, is_mall, rating, location, shop_url) VALUES (?, ?, ?, ?, ?, ?)",
                (shop_id, name, is_mall, rating, loc, f"https://shopee.vn/shop/{shop_id}"),
            )

        rng = random.Random(2026)
        today = date.today()

        for (
            item_id,
            shop_id,
            category_id,
            name,
            price,
            orig_price,
            comm_rate,
            total_sold,
            base_daily_sold,
            trend_slope,
            rating,
            reviews,
            tags,
        ) in PRODUCTS:
            product_url = f"https://shopee.vn/product/{shop_id}/{item_id}"
            affiliate_url = f"https://s.shopee.vn/aff-{shop_id}-{item_id}"

            # Generate 30 days of daily snapshots with campaign spikes (e.g., Double Day / Mid-Month Sale)
            daily_series = []
            for day_idx in range(30):
                d = today - timedelta(days=29 - day_idx)
                progress = day_idx / 29.0  # 0.0 -> 1.0
                growth_factor = 1.0 + (trend_slope - 1.0) * progress
                # Campaign spike on 1st, 15th, or double day (e.g. 12/12)
                spike = 1.0
                if d.day == d.month or d.day in (1, 15, 25):
                    spike = 1.75
                elif d.weekday() in (5, 6):
                    spike = 1.15

                noise = rng.uniform(0.86, 1.16)
                sold_today = max(8, int(round(base_daily_sold * growth_factor * spike * noise)))
                price_today = int(round(price * (0.95 if spike > 1.5 else 1.0) / 1000.0) * 1000)
                daily_series.append((d, price_today, sold_today))

            total_30d_sold = sum(x[2] for x in daily_series)
            running_sold = max(0, total_sold - total_30d_sold)
            running_reviews = max(0, reviews - int(total_30d_sold * 0.28))

            sold_7d = sum(x[2] for x in daily_series[-7:])
            prev_sold_7d = sum(x[2] for x in daily_series[-14:-7])
            sold_30d = total_30d_sold
            rev_7d = sum(x[1] * x[2] for x in daily_series[-7:])
            rev_30d = sum(x[1] * x[2] for x in daily_series)
            growth_7d = round(((sold_7d - prev_sold_7d) / max(1, prev_sold_7d)) * 100.0, 1)

            conn.execute(
                """
                INSERT INTO products (
                    item_id, shop_id, category_id, name, price, original_price,
                    commission_rate, historical_sold, sold_7d, sold_30d,
                    revenue_7d, revenue_30d, growth_rate_7d, rating, review_count,
                    stock, product_url, affiliate_url, tags
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    item_id,
                    shop_id,
                    category_id,
                    name,
                    price,
                    orig_price,
                    comm_rate,
                    total_sold,
                    sold_7d,
                    sold_30d,
                    rev_7d,
                    rev_30d,
                    growth_7d,
                    rating,
                    reviews,
                    rng.randint(180, 3500),
                    product_url,
                    affiliate_url,
                    tags,
                ),
            )

            for d, price_today, sold_today in daily_series:
                running_sold += sold_today
                running_reviews += int(round(sold_today * 0.28))
                conn.execute(
                    """
                    INSERT INTO product_snapshots (
                        item_id, snapshot_date, price, historical_sold,
                        daily_sold, daily_revenue, review_count
                    ) VALUES (?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        item_id,
                        d.isoformat(),
                        price_today,
                        running_sold,
                        sold_today,
                        sold_today * price_today,
                        running_reviews,
                    ),
                )

        kol_handle_to_info = {}
        for name, handle, platform, followers, focus, url, color in KOLS:
            cur = conn.execute(
                """
                INSERT INTO kols (name, handle, platform, followers, category_focus, channel_url, avatar_color)
                VALUES (?, ?, ?, ?, ?, ?, ?)
                """,
                (name, handle, platform, followers, focus, url, color),
            )
            kol_handle_to_info[handle] = (cur.lastrowid, platform, url)

        for idx, (handle, item_id, title, views, likes, clicks, days_ago) in enumerate(KOL_PROMO_SEED, start=1):
            kol_id, platform, base_url = kol_handle_to_info[handle]
            pub_date = (today - timedelta(days=days_ago)).isoformat()
            content_url = f"{base_url}/post/{1000 + idx}"
            short_url = f"https://s.shopee.vn/kol{kol_id}p{item_id}"
            conn.execute(
                """
                INSERT INTO kol_promotions (
                    kol_id, item_id, content_title, content_url, affiliate_short_url,
                    platform, views, likes, estimated_clicks, published_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (kol_id, item_id, title, content_url, short_url, platform, views, likes, clicks, pub_date),
            )

        return True

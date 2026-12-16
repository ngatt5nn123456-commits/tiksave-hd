# KaloShopee Analytics — Thống Kê Sản Phẩm, Doanh Số & KOL Shopee

Ứng dụng phân tích thị trường Shopee theo mô hình tương tự **Kalodata**, được thiết kế với dữ liệu bền vững, hợp pháp và chạy trực tiếp trên máy tính Windows mà không cần cài đặt phức tạp.

## Tính Năng Chính
1. **Bảng xếp hạng sản phẩm theo Ngành hàng**: Lọc theo ngành hàng, từ khóa, khoảng giá, Shopee Mall, số lượng KOL tối thiểu; sắp xếp theo Doanh thu 30 ngày, Lượt bán 30 ngày, Tăng trưởng 7 ngày, Hoa hồng Affiliate.
2. **Link sản phẩm & Link Affiliate**: Mở trực tiếp trang sản phẩm Shopee hoặc copy nhanh link chỉ với 1 cú nhấp.
3. **Ước lượng Doanh số & Biểu đồ 30 ngày**: Cơ chế `Daily Snapshot` lưu lịch sử giá và lượt bán hằng ngày để tính sản lượng & doanh thu ước tính 7 ngày / 30 ngày kèm biểu đồ trực quan.
4. **AI Gợi ý sản phẩm tương tự**: Tự động đối chiếu ngữ nghĩa tiếng Việt (TF-IDF Bigram + Đặc tính + Phân khúc giá) để gợi ý các sản phẩm đối thủ cạnh tranh trực tiếp, hỗ trợ nâng cấp Vector AI `gemini-embedding-001` khi nhập Gemini API Key.
5. **Thống kê & Quét Link KOL Quảng bá**:
   - Đếm số lượng KOL/KOC đang quảng bá cho từng sản phẩm kèm tổng lượt xem và danh sách bài đăng nguồn.
   - Công cụ **Quét Link KOL**: Dán mô tả video/bài viết chứa link Shopee (`shopee.vn/...-i.shop.item`, `shopee.vn/product/...`, `s.shopee.vn/...`, `shp.ee/...`) hoặc quét tự động qua **YouTube Data API v3**.
6. **Đồng bộ Shopee Affiliate Open API & Xuất Excel (`.xlsx`)**:
   - Tích hợp sẵn chuẩn ký xác thực `SHA256` của `open-api.affiliate.shopee.vn/graphql`.
   - Xuất báo cáo Excel `.xlsx` 3 sheet định dạng sẵn (*Thống kê sản phẩm*, *KOL quảng bá*, *Tổng quan ngành hàng*).

---

## Cách Chạy Chương Trình

### Cách 1: Bấm đúp file chạy nhanh (Khuyên dùng trên Windows)
Bấm đúp vào file **`chay_ung_dung.bat`** trong thư mục dự án. Trình duyệt sẽ tự động mở địa chỉ:
`http://127.0.0.1:8686`

### Cách 2: Chạy bằng dòng lệnh
```powershell
python app.py
```

---

## Cấu Trúc Thư Mục
* `app.py`: Máy chủ Web & REST API chính.
* `chay_ung_dung.bat`: File khởi động nhanh 1 chạm trên Windows.
* `backend/database.py`: Khởi tạo CSDL SQLite (`data/shopee_analytics.db`).
* `backend/shopee_affiliate.py`: Kết nối Shopee Affiliate GraphQL API v2 & nhập sản phẩm qua URL.
* `backend/snapshot_service.py`: Ghi nhận Snapshot mỗi ngày và ước lượng doanh thu 7/30 ngày.
* `backend/similarity_engine.py`: Động cơ AI tìm sản phẩm tương tự & đối thủ cùng phân khúc.
* `backend/kol_tracker.py`: Giải mã link Shopee Affiliate & quét bài đăng / kênh YouTube của KOL.
* `backend/exporter.py`: Xuất báo cáo Excel `.xlsx` nhiều sheet.
* `static/`: Giao diện Web Dashboard (`index.html`, `styles.css`, `app.js`).
* `tests/test_core.py`: Bộ kiểm thử tự động toàn bộ tính năng.

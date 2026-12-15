# TikSave HD — Web App Tải Video TikTok HD & Nhận Diện Giỏ Hàng

Chương trình Web App chuẩn di động (PWA) giúp tải video TikTok **Full HD không logo (No Watermark)** cho cả **video gắn giỏ hàng (TikTok Shop)** và **video không gắn giỏ**, tự động nhận diện sản phẩm đính kèm và phân loại rõ ràng.

## Tính năng nổi bật
- **Tải cả 2 loại video không dính logo**: Hỗ trợ cả chế độ **HD Chuẩn ĐT (H.264)** tương thích 100% thư viện Ảnh của iPhone/Android và **Ultra HD (1080p/720p gốc)**.
- **Nhận diện Giỏ hàng TikTok Shop chính xác**: Đọc trực tiếp cấu trúc `itemStruct` (`anchors`, `isECVideo`) từ TikTok để gắn nhãn `🛒 CÓ GẮN GIỎ HÀNG` (kèm tên sản phẩm, mã SP, giá/shop nếu có) hoặc `🎬 KHÔNG GẮN GIỎ` (không nhầm với nhãn CapCut hay vị trí).
- **Tải đơn hoặc hàng loạt**: Dán 1 link hoặc hàng chục link cùng lúc (tự tách link từ đoạn chữ sao chép trên app TikTok), lọc riêng mục **Có gắn giỏ** / **Không gắn giỏ** và bấm tải hàng loạt.
- **Tự động đặt tiền tố tên file**: File tải về điện thoại có sẵn nhãn `[GIO-HANG]_...mp4` hoặc `[KHONG-GIO]_...mp4`.
- **Hỗ trợ mở khóa video Shop bị hạn chế (`MEDIA_WITHHELD`)**: Cho phép bật lấy Cookie tự động từ trình duyệt hoặc dán `sessionid` / `cookies.txt` ngay trên giao diện.

## Cách chạy và mở trên điện thoại

### Cách 1: Dùng ngay qua Wi-Fi gia đình / văn phòng
1. Nháy đúp vào file `start_server.bat` (hoặc chạy `python server.py`).
2. Trên màn hình máy tính, bấm nút **QR ĐT** ở góc phải phía trên.
3. Kết nối điện thoại cùng mạng Wi-Fi, mở Camera quét mã QR để mở Web App.
4. *(Tùy chọn)* Thêm ra Màn hình chính điện thoại để dùng như ứng dụng độc lập:
   - **iPhone (Safari)**: Bấm **Chia sẻ** → **Thêm vào MH chính**.
   - **Android (Chrome)**: Bấm **⋮** → **Cài đặt ứng dụng / Thêm vào màn hình chính**.

### Cách 2: Đưa lên Cloud miễn phí để dùng qua 4G/5G mọi lúc (không cần bật máy tính)
Dự án đã có sẵn `Dockerfile` và `requirements.txt`. Bạn có thể đẩy thư mục này lên GitHub và triển khai miễn phí trên **Render.com**, **Railway**, hoặc **HuggingFace Spaces (Docker)** để có đường dẫn `https://...` riêng dùng mọi nơi.

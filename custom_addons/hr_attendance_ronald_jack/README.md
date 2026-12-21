# Ronald Jack D2000 cho Odoo 20

Module cho một máy và một công ty. Quản trị viên tải lượt chấm, liên kết mã nhân viên rồi duyệt từng ngày. Việc tải lịch sử không tự ghi vào hr.attendance.

## Cài đặt

1. Sao lưu và thử trên cơ sở dữ liệu thử nghiệm. Thêm custom_addons vào addons_path của Odoo.
2. Dùng đúng Python chạy Odoo để cài thư viện bằng lệnh `python -m pip install pyzk==0.9`.
3. Đặt ba biến môi trường sau trong tiến trình chạy Odoo, kể cả worker chạy lịch. Giữ giá trị thực ngoài Git và không đưa vào log.
   - `D2000_HOST` là IP của máy chấm công trên LAN, dùng TCP 4370.
   - `D2000_MAC` là địa chỉ MAC gồm sáu cặp ký tự cách nhau bằng dấu hai chấm.
   - `D2000_COMM_KEY` là khóa giao tiếp dạng số theo cấu hình trên thiết bị.
4. Khởi động lại Odoo, cập nhật danh sách ứng dụng và cài hr_attendance_ronald_jack. Cần quyền quản trị hệ thống và quyền ghi Chấm công.

## Vận hành

- Chọn đúng công ty trước lần tải đầu tiên. Vào Chấm công D2000 → Lượt gốc → Tải lịch sử D2000. Đối chiếu số lượt với thiết bị. Tải lại để kiểm tra chống trùng.
- Trong Liên kết nhân viên, đối chiếu mã trên máy với hồ sơ. Nếu đã tái sử dụng mã, kiểm tra kỹ trước khi duyệt lịch sử. Liên kết bị khóa sau khi duyệt.
- Trong Duyệt bảng công, kiểm tra từng ngày rồi bấm Duyệt và ghi công. Giờ đầu và cuối trong ngày theo giờ Việt Nam được lưu dưới dạng UTC. Không trừ nghỉ trưa hay ghép ca qua đêm. Kiểm tra các ngày ngắn hoặc dài bất thường.
- Ngày chưa kết thúc, ngày trước mốc sản xuất 13/05/2016 và ngày thiếu hai thời điểm khác nhau bị chặn. Tải lại sau nửa đêm để cập nhật. Lượt đến muộn sau duyệt chỉ tạo cảnh báo. Đối chiếu thủ công nếu cần sửa bảng công.
- Tác vụ D2000 - Chỉ tải lượt gốc mặc định tắt. Chỉ bật trong Tác vụ theo lịch sau khi thử thành công. Kiểm tra công ty mặc định và quyền của người chạy. Tăng khoảng cách một phút nếu việc tải lại toàn bộ lịch sử tốn nhiều thời gian.
- pyzk đọc danh sách người dùng trong bộ nhớ để giải mã lượt. Không tải mẫu vân tay, không xóa dữ liệu máy. Module lưu mã, thời điểm, trạng thái và liên kết phục vụ duyệt công.

## Bảo mật cấu hình

Cấp ba biến cho tài khoản dịch vụ Odoo ở máy chủ. Không ghi giá trị vào mã nguồn, tham số dòng lệnh, ảnh chụp hoặc tệp trong repo. Module không tự đọc tệp .env. Giữ chế độ verbose của SDK tắt. Chỉ dùng dữ liệu giả trong kiểm thử. Nếu khóa bị công khai, đổi khóa trên máy và cập nhật cấu hình dịch vụ trước khi đồng bộ lại.

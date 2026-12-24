# Ronald Jack D2000 cho Odoo 20

Module cho một máy và một công ty. Quản trị viên tải lượt chấm, liên kết mã nhân viên rồi duyệt từng ngày. Việc tải lịch sử không tự ghi vào hr.attendance.

Quản lý D2000 có thể vào **Báo cáo → Xuất bảng công tính lương** để tải CSV của các ngày đã duyệt trong khoảng ngày chọn. Tệp dùng giờ vào/ra và tổng giờ Odoo ghi trong `hr.attendance`; chưa tính lương, tăng ca, bảo hiểm hoặc thuế.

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

## Xem lại hồ sơ từ D2000 (20.0.1.1.0)

Khi nâng cấp, sao lưu cơ sở dữ liệu và filestore, sau đó nâng cấp riêng module. Trong Chấm công D2000 → Liên kết nhân viên, bấm **Tải tên từ D2000**. Lần tải này lưu mã và tên hiển thị của mọi người dùng trên máy, kể cả người chưa có lượt chấm. Mã đã biến mất khỏi danh sách vẫn giữ lịch sử và liên kết. Lịch tải lượt gốc hoạt động độc lập. Tải lại danh sách sau khi đổi tên hoặc thêm người trên máy.

- Với nhân viên đã có hồ sơ, chọn ở cột Nhân viên Odoo và lưu. Việc đổi tên trên máy không đổi tên trong hồ sơ.
- Với người mới, chọn Tạo nhân viên trên một dòng hoặc chọn nhiều dòng chưa liên kết rồi bấm Xem lại và tạo nhân viên. Sửa tên viết tắt thành họ tên đúng, loại tài khoản thử nghiệm khỏi lựa chọn. Bấm Hủy để quay lại hoặc Xác nhận tạo và liên kết để tạo hồ sơ. Cần quyền tạo nhân viên. Không tạo tài khoản đăng nhập hay tự duyệt công.
- Trùng tên sau khi bỏ dấu, khoảng trắng và khác biệt hoa thường sẽ chặn cả lô, kể cả khi hồ sơ cũ đã lưu trữ. Nếu hai người thực sự trùng tên, tạo hồ sơ riêng trong Nhân viên rồi liên kết thủ công. Tên viết tắt khác họ tên đầy đủ vẫn cần đối chiếu bằng tay.
- Tên trên máy trong Lượt gốc và Duyệt bảng công là tên gần nhất đã tải cho mã đó. Nếu mã từng được dùng cho người khác, cần kiểm tra lịch sử trước khi duyệt.

## Gửi nhân viên và nhận sự kiện (20.0.1.2.0)

Xem [hướng dẫn Windows, điều kiện cấp mã và đăng ký tại máy](WINDOWS.md). Chế độ tự gửi hồ sơ mới và đăng ký từ xa mặc định tắt.

### Menu và đồng bộ (1.9.0)

Chấm công D2000 có bốn mục chính

- **Nhân viên** để liên kết mã và gửi hồ sơ lên máy.
- **Bảng công** để xem công theo ngày và lượt chấm từ máy.
- **Báo cáo** để xem giờ theo nhân viên và tháng. Giờ giữa lượt đầu và cuối chưa trừ giờ nghỉ.
- **Cài đặt** để mở lịch làm việc Odoo, đồng bộ ngày giờ D2000 và dọn dữ liệu cũ.

Trong Lịch làm việc, cấu hình các ngày và giờ làm rồi gán lịch cho từng nhân viên trong hồ sơ Odoo. Lịch làm việc được lưu ở Odoo. Đồng bộ ngày giờ máy đặt đồng hồ D2000 theo giờ Việt Nam của máy chủ. Việc gửi lịch ca và ngày nghỉ xuống thiết bị chưa được hỗ trợ.

Sau khi cấu hình D2000_HOST, D2000_MAC, D2000_COMM_KEY cho tiến trình Odoo và tải danh sách cho một công ty, tác vụ “D2000 - Tự đồng bộ chấm công” đọc lịch sử mỗi phút. Kiểm tra tác vụ trong Cài đặt kỹ thuật → Hành động theo lịch. Thời gian thực tế phụ thuộc mạng và lịch chạy Odoo.

Với ngày hiện tại, lượt đầu tạo bản ghi vào làm, lượt sau cập nhật giờ ra theo lượt cuối. Cách tính giả định một ca mỗi ngày. Máy có nhiều ca hoặc lượt nghỉ giữa ca cần đối chiếu trước khi dùng tính lương. Bản ghi đã sửa thủ công không bị tác vụ ghi đè. Ngày thiếu lượt cần được quản lý xử lý. Sau ngày làm việc, duyệt bảng công để xác nhận bản ghi tự động.

### Xóa nhật ký gửi lỗi (1.9.1)

Quản trị viên có thể xóa các yêu cầu gửi ở trạng thái lỗi hoặc đã hủy trong Nhật ký gửi D2000. Yêu cầu đang chờ và yêu cầu đã gửi thành công được giữ lại. Xóa nhật ký không xóa nhân viên hoặc dữ liệu trên thiết bị.

# D2000 trên Odoo 20 • 20.0.1.2.0

## Cập nhật Windows Server

Dùng tài khoản khởi chạy Odoo, cùng môi trường Python có pyzk 0.9 và ba biến D2000_HOST, D2000_MAC, D2000_COMM_KEY. Không lưu giá trị vào Git. Mỗi bộ biến phục vụ một máy và một công ty. Không để bản sao thử nghiệm trỏ về thiết bị sản xuất. Chỉ người quản trị có quyền HR phù hợp sử dụng các chức năng gửi.

1. Sao lưu database và filestore, kiểm tra bản sao. Đợi hết yêu cầu gửi đang thực hiện, dừng bộ lắng nghe nếu có, rồi dừng Odoo khi người dùng đã lưu việc. Xác nhận cổng cũ đã được giải phóng. Chạy từng lệnh tại thư mục repo trong CMD. Các ví dụ dùng database odoo20.
2. Kiểm tra Git đang ở main và không có sửa đổi cục bộ cần giữ. Pull và nâng cấp riêng module.

```cmd
git status -sb
git pull --ff-only origin main
.venv\Scripts\python.exe odoo-bin -c odoo.conf -d odoo20 -u hr_attendance_ronald_jack --stop-after-init --no-http --max-cron-threads=0
echo %ERRORLEVEL%
```

3. Nếu nâng cấp thành công, chạy Odoo và làm mới trình duyệt bằng Ctrl + F5. Nếu lỗi, lưu log đã che thông tin thiết bị và kiểm tra trước khi tiếp tục.

```cmd
.venv\Scripts\python.exe odoo-bin -c odoo.conf
```

## Cấp mã cho nhân viên

1. Vào Chấm công D2000 → Liên kết nhân viên → Tải tên từ D2000. Kiểm tra công ty và liên kết thủ công tài khoản đã có. Không cấp lại mã cho người có biệt danh khác trên máy. Không dùng phần mềm khác để thay đổi danh sách cùng lúc.
2. Thử một nhân viên mới được phép chấm công. Trong Nhân viên → hồ sơ → Máy chấm công, nhập tên ngắn nếu cần. Tên được chuyển sang không dấu. Giới hạn 8 hoặc 24 ký tự theo định dạng bản ghi. Bấm Gửi xuống D2000 và xác nhận. Hoặc chọn nhiều dòng chưa liên kết ở Chấm công D2000 → Gửi nhân viên.
3. Nhật ký gửi cho biết mã, trạng thái và lý do. Tác vụ xử lý tối đa 3 yêu cầu mỗi lượt, mặc định một phút. Có thể hủy khi còn chờ. Nếu máy mất kết nối sau khi ghi, hãy tải lại danh sách và kiểm tra mã thực trước khi thử lại. Ghi trên thiết bị không thể hoàn tác bằng rollback Odoo. Nếu đã có mã, liên kết thủ công. Không tự xóa khi nhân viên nghỉ.
4. Kiểm tra lại mã và quyền thường trên máy, kiểm tra quét thật trước khi gửi nhiều người. Chỉ đổi tên tài khoản thường do module tạo, đúng mã, UID và tên, không có thẻ, mật khẩu hoặc nhóm riêng, trên máy dạng 72 byte. Với hồ sơ khác, thao tác tại máy.
5. Tùy chọn Tổng quan → Tự gửi nhân viên tạo mới mặc định tắt. Khi bật, các hồ sơ nhân viên mới đang hoạt động của công ty hiện tại được xếp hàng, bao gồm hồ sơ nhập hàng loạt. Hồ sơ tạo từ chức năng nhập người từ máy được loại trừ. Tắt trước khi nhập nhân sự không cần chấm công. Không tự gửi các hồ sơ cũ.

## Đăng ký vân tay

Ưu tiên đăng ký trực tiếp tại D2000. Nếu firmware hỗ trợ và đã kiểm tra với tài khoản thử, đặt biến D2000_ALLOW_ENROLL bằng 1 cho tiến trình Odoo và khởi động lại. Mặc định chức năng tắt. Chỉ dùng khi người cần đăng ký đứng tại thiết bị và đã xác nhận vị trí ngón 0 còn trống. Dừng listener trước khi thử, tránh thời điểm đông người. Nút Đăng ký vân tay lần đầu gửi yêu cầu trực tiếp, có thể chờ tới khi máy phản hồi. Không thử lại nếu chưa kiểm tra kết quả trên máy. Mốc xác nhận trong Odoo chỉ ghi nhận lần đăng ký do module thực hiện. Không tải mẫu vân tay, không suy luận trạng thái các ngón khác. Gỡ biến và khởi động lại để tắt.

## Nhận sự kiện trực tiếp và đồng bộ bù

Giữ lịch tải hiện tại cho tới khi thử thành công. Mở CMD thứ hai tại thư mục repo trên cùng Windows Server. Bộ lắng nghe dùng Odoo shell, không mở cổng web. Không chạy đồng thời nhiều bản cho cùng máy.

```cmd
custom_addons\hr_attendance_ronald_jack\scripts\listen.cmd odoo20
```

Mở Tổng quan kiểm tra thời điểm đọc lịch sử và tín hiệu gần nhất. Thử chấm một lần, kiểm tra tên, giờ và số lượt. Khi SDK báo sự kiện, bộ lắng nghe đọc lại lịch sử để đối chiếu thay vì ghi thẳng gói tin chưa xác minh. Tự đối chiếu định kỳ 5 phút, thử lại sau 10 giây nếu mất kết nối. Có thể chậm hơn khi dữ liệu lớn, khi đăng ký vân tay hoặc khi thiếu sự kiện. Hai bảng Lượt gốc và Duyệt bảng công tải lại từ Odoo mỗi 5 giây khi mở trang đầu và không chọn dòng. Bảng công chính thức vẫn cần duyệt. Nếu firmware không phát sự kiện, dừng listener bằng Ctrl+C và giữ lịch 1 phút. Không tắt lịch trước khi xác minh hoạt động.

Để chạy lúc đăng nhập Windows, dừng bản chạy tay và chạy lệnh sau trong PowerShell bằng tài khoản đã cấu hình biến môi trường người dùng. Tác vụ chỉ chạy khi tài khoản đăng nhập. Nếu cần chạy ngay khi khởi động máy, quản trị viên Windows cần cấu hình Task Scheduler với tài khoản dịch vụ, quyền và biến môi trường tương ứng. Không lưu thông tin đăng nhập trong script.

```powershell
.\custom_addons\hr_attendance_ronald_jack\scripts\register-listener.ps1 -Database odoo20
```

Dùng Task Scheduler để kiểm tra, bắt đầu, dừng hoặc vô hiệu hóa tác vụ Odoo-D2000-odoo20. Dừng trước khi nâng cấp Odoo. Nếu dùng lịch dự phòng, theo dõi mục Chỉ tải lượt gốc, tránh giảm chu kỳ xuống vài giây.

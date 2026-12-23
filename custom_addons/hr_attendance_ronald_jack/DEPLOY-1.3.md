# TDB Attendance · Triển khai Windows và Odoo 20

## Máy tính của quản lý

1. Giải nén gói Windows x64, giữ nguyên thư mục runtime. Chạy Kiem-tra.cmd để kiểm tra ngoại tuyến. Sau đó mở TDB Attendance.exe. Không cần quyền quản trị máy tính để chạy ứng dụng.
2. Trong Tổng quan, nhập địa chỉ gốc Odoo nội bộ và chọn **Mở Odoo**. Dùng tài khoản cá nhân đã được cấp quyền. Vào **Chấm công D2000 → Tổng quan**, **Lượt gốc**, **Phân tích lượt chấm** hoặc **Duyệt bảng công**. Xác nhận ngày, mã, nhân viên và giờ trước khi duyệt. Việc duyệt tạo bản ghi chấm công thật.
3. Để xem trực tiếp trong ứng dụng, nhập địa chỉ Odoo dạng IPv4 LAN ở Tổng quan. Trong Từ Odoo, nhập database và API key RPC cá nhân. Mở **Bảng công Odoo → Tải bảng công**. Xem tối đa 500 dòng mới nhất, theo tên trên máy. Dùng Odoo để xem toàn bộ, xuất và duyệt. Không cần khóa thiết bị. Ưu tiên HTTPS. Nếu đang dùng HTTP, tránh truyền khóa có quyền cao. Có thể bỏ qua API và chỉ dùng trình duyệt.
4. Quản trị thiết bị là chế độ riêng. Không chia sẻ IP, MAC, Comm Key, API key hoặc bản sao lịch sử kèm bộ cài. Phân quyền Odoo chỉ áp dụng cho dữ liệu qua Odoo. Người có khóa D2000 và kết nối mạng tới máy có thể điều khiển trực tiếp. Chỉ cho phép máy quản trị truy cập TCP 4370.
5. Nếu ứng dụng báo thiếu thư viện Visual C++, xem [Microsoft Visual C++ x64](https://learn.microsoft.com/en-us/cpp/windows/latest-supported-vc-redist). Bộ EXE chưa ký số và chưa chạy thử trên Windows thực. Không tắt phần mềm bảo vệ máy.

## Máy chủ Windows chạy Odoo

Gói module nâng từ 20.0.1.2.0 lên 20.0.1.3.0, dựa trên nhánh main tại e9be3e26. Không chứa database, biến môi trường hay cấu hình công ty. Thực hiện trên bản sao trước. Các lệnh dưới đây dùng CMD ở thư mục Odoo, hãy dùng đúng tên database của môi trường đang xử lý. Môi trường thử phải tách khỏi máy chấm công thật, tắt listener, tác vụ định kỳ và thư gửi đi.

1. Ghi nhận phiên bản code và sao lưu nguyên thư mục module cũ bên ngoài addons_path. Dừng listener và Odoo đúng cách trong thời gian bảo trì. Sao lưu cả database và filestore. Dùng tên ZIP mới để tránh ghi đè. Chờ lệnh hoàn tất và thử phục hồi trên máy thử trước khi nâng cấp.

```bat
cd /d C:\odoo20\odoo
if not exist C:\odoo20\backup mkdir C:\odoo20\backup
.venv\Scripts\python.exe odoo-bin db -c odoo.conf dump odoo20 C:\odoo20\backup\before_d2000_130.zip
.venv\Scripts\python.exe -m zipfile -t C:\odoo20\backup\before_d2000_130.zip
.venv\Scripts\python.exe -c "from zk import ZK; import packaging; print('SDK OK')"
```

2. Chỉ tiếp tục sau khi sao lưu thành công. Giải nén ZIP module vào thư mục tạm. Dùng thư mục hr_attendance_ronald_jack bên trong để thay thế đúng module trong custom_addons. Không lồng hai cấp thư mục trùng tên. Giữ nguyên odoo.conf, biến môi trường và virtualenv. Code có thể được quản lý bằng Git, cần đưa các thay đổi vào nhánh triển khai trước lần cập nhật máy chủ tiếp theo.
3. Chạy nâng cấp riêng module trong cửa sổ bảo trì, sau khi thử trên database bản sao bằng tên tương ứng.

```bat
cd /d C:\odoo20\odoo
.venv\Scripts\python.exe odoo-bin -c odoo.conf -d odoo20 -u hr_attendance_ronald_jack --stop-after-init --no-http --max-cron-threads=0
```

4. Khi lệnh kết thúc thành công, khởi động lại Odoo theo cách đang vận hành. Chỉ chạy một tiến trình phục vụ cổng Odoo. Mở module và kiểm tra danh sách, mã đã liên kết, công đã duyệt, công ty, quyền. Sau đó bật lại listener nếu trước đây đã dùng. Nếu nâng cấp lỗi, giữ dịch vụ dừng và khôi phục code, database, filestore cùng phiên bản từ bản sao đã kiểm tra.
5. Odoo dùng D2000_HOST, D2000_MAC và D2000_COMM_KEY từ môi trường máy chủ. Đăng ký lần đầu từ Odoo chỉ áp dụng cho hồ sơ do Odoo quản lý và cần D2000_ALLOW_ENROLL=1 cùng nhân viên đang ở máy.

## Cấp quyền

Vào **Cài đặt → Người dùng và công ty → Người dùng**. Mở tài khoản nội bộ đúng công ty, tìm **Chấm công D2000** trong quyền truy cập. Cấp riêng cho từng người, lưu và đăng nhập lại.

| Nhu cầu | Quyền |
|---|---|
| Xem tổng quan, tải tên và lượt chấm, xem nhật ký | Nhân sự D2000 |
| Như trên và thêm menu phân tích | Quản lý D2000 |
| Duyệt và ghi công | Vai trò D2000 và quyền tạo chấm công cho nhân viên liên quan. Với quản lý toàn công ty, chọn Attendances → Officer: Manage all attendances nếu đúng phạm vi công việc |
| Xuất Excel hoặc CSV từ Odoo | Quyền xuất dữ liệu chuẩn của Odoo, áp dụng cả ngoài module. Chỉ cấp khi cần |
| Gửi nhân viên và đăng ký vân tay từ Odoo | Vai trò D2000 và quyền nhân sự phù hợp để sửa hồ sơ |
| Đổi liên kết, tạo từ danh sách máy, đổi cấu hình, đồng bộ giờ, khởi động lại | Quản trị hệ thống |

Vai trò D2000 cho phép đọc bản ghi trong các công ty được phép, không giới hạn theo phòng ban. Chọn đúng công ty chính. Module quản lý một thiết bị cho một công ty. Quyền của các nhóm khác được cộng dồn.

## Nghiệm thu

- Đăng nhập bằng tài khoản quản lý thử. Kiểm tra danh sách, báo cáo và xuất theo quyền. Đảm bảo tài khoản này không thuộc nhóm quản trị và không thấy Cài đặt máy.
- Trên database thử nghiệm, kiểm tra duyệt ngày đủ điều kiện và chặn duyệt trùng. Không tạo lượt giả trên dữ liệu thật.
- Đăng nhập quản trị. Chọn **Cài đặt máy → Đọc thông số**. Địa chỉ mạng bị ẩn. Không ghi thử lên thiết bị đang chấm công. Chỉ áp dụng thay đổi đã hiểu rõ. 11 tham số có giới hạn, việc ghi phụ thuộc firmware. Đổi định dạng xem trên Windows không tự đổi giờ máy.
- Tài liệu Windows chi tiết nằm ở HUONG-DAN.txt trong ZIP. Không chạy thao tác ghi đồng thời từ nhiều ứng dụng.

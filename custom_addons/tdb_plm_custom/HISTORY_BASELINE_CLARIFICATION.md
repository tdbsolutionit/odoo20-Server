# Mục 8. Làm rõ bản ghi “Bản vẽ gốc ban đầu”

## Kết luận xác minh

### Bản ghi được tạo lúc nào?

Trong code cũ, “Bản vẽ gốc ban đầu” được tạo ở lần tính số đếm lịch sử đầu tiên mà tài liệu đã có file và chưa có history. Việc này có thể xảy ra khi mở form lần đầu. Dòng lịch sử lưu tên và nội dung file có tại lúc tính số đếm, nên không nhất thiết phản ánh nội dung lúc tạo tài liệu.

### Việc tạo bản ghi có chủ đích không?

Có chủ đích trong code cũ. Hàm `_compute_history_count()` gọi trực tiếp hàm tạo snapshot và đặt mô tả “Bản vẽ gốc ban đầu”. Kết quả này xác nhận cách code được triển khai. Tài liệu yêu cầu không ghi nhận việc PM đã phê duyệt đây là quy ước nghiệp vụ.

### Số phiên bản bắt đầu từ đâu?

Snapshot đầu tiên mang số `v1`, tương ứng `version_number = 1`. Lịch sử tệp có dãy số riêng, độc lập với Engineering Revision của tài liệu. Trên code hiện tại, tạo tài liệu và mở lịch sử đều không sinh baseline. `v1` xuất hiện khi Check-in lần đầu hoặc khi lưu nội dung ngay trước lần ghi đè đầu tiên, tùy thao tác nào xảy ra trước.

## Giải thích kết quả tăng hai dòng trong E07

Trong code cũ, nếu lần tính số đếm đầu tiên và lần Check-in cùng nằm trong khoảng quan sát của bài thử, mỗi thao tác có thể tạo một dòng lịch sử riêng. Đây là lý do cần phân biệt dòng “Bản vẽ gốc ban đầu” với dòng ghi nhận Check-in khi phân tích kết quả cũ.

## Kết quả xác minh

Kiểm tra được thực hiện bằng Odoo shell trên cơ sở dữ liệu thử, với hai tài liệu có nội dung ban đầu A. Trên tài liệu thứ nhất, sau khi tạo và sau khi đọc số đếm cùng danh sách lịch sử, số dòng đều bằng 0. Lần Check-in đầu tiên tạo đúng một dòng `v1` chứa A và có mô tả “Lưu khi Check-in bản vẽ”. Trên tài liệu thứ hai, việc ghi đè A bằng B tạo đúng một dòng `v1` chứa A, còn tệp hiện tại chứa B. Dữ liệu thử được rollback sau khi kiểm tra.

## Tiêu chí đối chiếu bài thử

E03 dùng tài liệu mới chưa từng ghi đè. Sau khi đọc danh sách lịch sử, số dòng vẫn phải bằng 0. Sau lần Check-in đầu tiên, số dòng tăng một và `v1` phải chứa đúng nội dung lúc Check-in.

E07 ghi số dòng trước và sau từng thao tác. Với tài liệu đã có history mà người dùng chưa Check-out, Check-in phải bị từ chối và số dòng không đổi. Ngoại lệ Check-in lần đầu vẫn có thể kiểm tra sau khi mở danh sách lịch sử vì thao tác đọc không tạo bản ghi.

E10 đối chiếu nội dung hoặc checksum theo snapshot đã xác định trong quá trình thử. Số `v1` là thứ tự snapshot, nên mô tả và thời điểm ghi quyết định nội dung nào được mong đợi. Cơ chế cũ có thể làm thay đổi cách gán fixture cho `v1`, nhưng riêng điều đó chưa chứng minh nguyên nhân sai checksum của một lần thử cụ thể.

Hiện không có quy tắc tạo baseline riêng ngay khi tạo tài liệu. Nếu cần bổ sung quy tắc đó, tiêu chí “chưa có history” của ngoại lệ Check-in lần đầu cần được xác định lại cùng với yêu cầu về baseline.

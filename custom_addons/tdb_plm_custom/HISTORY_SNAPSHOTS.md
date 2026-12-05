# Phiên bản lịch sử tệp CAD

`vN` là số thứ tự snapshot của một tài liệu CAD, độc lập với Engineering Revision và số lần Check-in. Hệ thống lưu nội dung ngay trước khi ghi đè hoặc tại thời điểm Check-in. Nếu nội dung giống snapshot gần nhất, hệ thống dùng lại snapshot đó, trừ các luồng chủ động yêu cầu tạo snapshot riêng. Chỉ mở danh sách lịch sử sẽ không tạo phiên bản.

Ví dụ, tài liệu có nội dung A, sau đó sửa và Check-in B rồi C. Nếu chưa có lịch sử trước đó, các snapshot là `v1 = A`, `v2 = B`, `v3 = C`. Khi khôi phục `v1`, hệ thống giữ các bản đã lưu và ghi thêm snapshot chứa A sau khi khôi phục.

Tải và khôi phục chỉ dùng nội dung lưu trong trường `datas` của snapshot được chọn. Dòng thiếu dữ liệu không thể tải hoặc khôi phục. Các snapshot cũ có sẵn dữ liệu không được suy đoán lại từ tệp hiện tại, từ tên tệp hay từ snapshot khác.

Với Assembly, ZIP chứa đúng snapshot của file Assembly gốc. Các Part và Sub-Assembly đi kèm được lấy theo cây tham chiếu của tài liệu tại lúc tải, trong phạm vi quyền đọc của người dùng. Chúng không phải là bộ snapshot được chụp đồng thời với Assembly.

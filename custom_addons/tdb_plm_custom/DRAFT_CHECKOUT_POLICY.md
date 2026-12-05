# Đề xuất chính sách cảnh báo khi tài liệu bản thảo được giữ Check-out quá lâu

## Quyết định đề nghị

Đề nghị nhắc người đang Check-out sau một ngày làm việc, yêu cầu phản hồi sau hai ngày và chuyển quản trị viên PLM xem xét sau ba ngày. Khi đến hạn, người đang làm việc vẫn có thể Check-in. Chỉ người có quyền Force Unlock mới được quyết định phá khóa sau khi xem xét tình trạng file trên máy kỹ sư.

Hiện phiên Check-out chưa có thời hạn tự hết hiệu lực (TTL). Các mốc dưới đây là đề xuất để PM phê duyệt. Mục đích là phát hiện sớm tài liệu đang cản trở người tiếp theo, đồng thời bảo vệ phần thiết kế có thể mới chỉ được lưu trong SolidWorks.

## Phạm vi và cách tính hạn

Áp dụng cho từng phiên Check-out còn mở của một tài liệu CAD ở trạng thái Bản thảo, kể cả Part và Assembly. Việc một người đang giữ Key chỉ thuộc phạm vi cảnh báo khi người đó có phiên Check-out. Mỗi file và mỗi revision được theo dõi theo phiên của chính nó.

Thời gian bắt đầu là thời điểm Check-out thành công. Một ngày làm việc được tính đến cùng giờ của ngày làm việc kế tiếp theo lịch và múi giờ của công ty, bỏ qua ngày nghỉ. Ví dụ, nếu kỹ sư Check-out lúc 15 giờ thứ Sáu và công ty nghỉ cuối tuần, mốc nhắc đầu tiên là 15 giờ thứ Hai nếu hôm đó là ngày làm việc. Việc mở lại tài liệu, lưu vào máy cá nhân hoặc bấm Check-out lặp lại trên cùng phiên đều giữ nguyên hạn.

## Các mốc xử lý

| Thời điểm | Người nhận | Hành động đề nghị |
| --- | --- | --- |
| Sau một ngày làm việc | Người đang Check-out | Nhận lời nhắc trong Odoo. Nếu đã sửa xong, thực hiện Check-in. Nếu không còn cần chỉnh sửa, kiểm tra phần việc cục bộ trước khi chọn Undo Check-out. |
| Sau hai ngày làm việc | Người đang Check-out | Nhận thông báo quá hạn, kèm lựa chọn Check-in hoặc đề nghị gia hạn nếu công việc còn tiếp diễn. |
| Sau ba ngày làm việc | Quản trị viên PLM phụ trách và người đang Check-out | Quản trị viên liên hệ kỹ sư, xác định còn thay đổi chưa gửi hay có người đang chờ file, rồi quyết định gia hạn hoặc xử lý khóa. |

Thông báo trong Odoo cần ghi tên file, revision, người Check-out, thời điểm bắt đầu, hạn phản hồi và liên kết đến tài liệu. Mỗi mốc chỉ phát một thông báo cho mỗi người nhận trong cùng phiên. Nếu hệ thống tạm dừng rồi hoạt động lại, chỉ gửi thông báo ở mốc cao nhất đã đến. Trước khi gửi, hệ thống kiểm tra phiên còn mở và tài liệu còn là bản thảo. Khi phiên kết thúc, các lời nhắc đang chờ của phiên đó hết hiệu lực.

## Gia hạn và phá khóa

Kỹ sư đề nghị gia hạn ngay trên tài liệu, ghi lý do và thời điểm dự kiến Check-in. Quản trị viên PLM xác nhận hạn mới. Trong khi chờ xác nhận, các mốc ban đầu vẫn có hiệu lực. Khi đã duyệt, hệ thống hiển thị hạn mới cho cả hai bên và chuyển quản trị viên xem xét lại nếu đến hạn mà phiên vẫn mở. Thời điểm Check-out ban đầu được giữ lại để biết tổng thời gian giữ file.

Khi cần giải phóng file cho người khác, quản trị viên ưu tiên để kỹ sư tự Check-in phần việc còn giá trị. Nếu kỹ sư vắng mặt và dự án phải tiếp tục, quản trị viên dùng Force Unlock theo quyền hiện có, ghi rõ lý do và thông báo cho kỹ sư. Bản trên máy chủ là căn cứ để người tiếp theo làm việc. Khi quay lại, kỹ sư giữ một bản sao cục bộ và đối chiếu với bản trên máy chủ trước khi lấy lại Key và Check-out để đưa phần sửa còn cần thiết vào tài liệu.

Lời nhắc và quyết định gia hạn được ghi trong phần trao đổi của tài liệu để nhóm tra cứu. Chỉ thao tác Force Unlock thực tế mới ghi sự kiện phá khóa vào nhật ký kiểm toán, với người thực hiện, người giữ khóa trước đó, lý do và thời điểm. Cảnh báo và gia hạn không tạo snapshot hoặc tăng số phiên bản file.

## Tiêu chí nghiệm thu khi triển khai

Trên một Part bản thảo, cho cùng một phiên lần lượt đi qua ba mốc và chạy tác vụ cảnh báo hai lần ở mỗi mốc. Người nhận phải đúng theo bảng, mỗi người chỉ nhận một thông báo tại mỗi mốc và kỹ sư vẫn Check-in được sau hạn. Với một Assembly, kết thúc phiên bằng Check-in hoặc Undo trước hạn rồi mở phiên mới. Lời nhắc của phiên cũ phải dừng và thời hạn của phiên mới tính từ lần Check-out mới.

Với phiên được gia hạn, kiểm tra rằng quản trị viên chỉ nhận yêu cầu xem xét tiếp theo tại hạn đã duyệt. Với phiên bị Force Unlock, kiểm tra có đúng một sự kiện phá khóa, nội dung file trên máy chủ được bảo toàn và lần Check-in muộn từ phiên cũ bị chặn. Tài liệu chỉ giữ Key hoặc đã chuyển khỏi trạng thái Bản thảo phải được loại khỏi lượt gửi cảnh báo.

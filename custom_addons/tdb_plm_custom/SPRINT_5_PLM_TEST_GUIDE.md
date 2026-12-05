# Hướng dẫn kiểm thử PLM Sprint 5

## 1. Chuẩn bị môi trường và dữ liệu

Dùng cơ sở dữ liệu thử đã cập nhật các module PLM theo mã cần nghiệm thu. Trong SolidWorks, xác nhận Add-in đang trỏ đến cùng máy chủ và cùng cơ sở dữ liệu với Odoo Web. Ghi lại mã nguồn đang chạy, tên cơ sở dữ liệu và phiên bản Add-in để PM có thể tái hiện kết quả. Dùng tài khoản kỹ sư A, kỹ sư B, quản trị viên PLM và một tài khoản người dùng nội bộ không thuộc nhóm PLM. Cho A và B quyền thao tác trên tài liệu thử để kiểm tra được quy tắc giữ Key sau khi đã qua lớp phân quyền.

Tạo một Assembly với hai Part thử, chèn Part thứ nhất hai lần và Part thứ hai một lần. Lưu bộ CAD vào một thư mục thử riêng, đưa các file vào PLM theo luồng thông thường và ghi lại Engineering Revision, số lượng, tên file và ID của từng tài liệu. Chuẩn bị thêm một Part bản thảo có nội dung và một snapshot đã tạo. Dùng Part riêng cho các ca Check-in lần đầu, vì các ca đó yêu cầu lịch sử và danh sách Check-out đều trống.

Giữ một bảng kết quả với mã ca, tài khoản, ID tài liệu, trạng thái trước và sau, kết quả thực tế và ảnh hoặc log. Các ca chưa thao tác được trên SolidWorks cần ghi là “Chưa chạy”.

### Trình tự thao tác trên local 8070

| Bước | Thao tác | Dấu hiệu để chuyển bước |
| --- | --- | --- |
| 1 | Mở `http://192.168.103.120:8070/web/login?db=odoo20`, đăng nhập và mở PLM → Tài liệu. Trong SolidWorks, đăng nhập Add-in vào cùng máy chủ và database. | Hai ứng dụng hiển thị cùng bộ tài liệu thử. |
| 2 | Tạo `CYP-ASM01.SLDASM`, `CYP-PART-A.SLDPRT` và `CYP-PART-B.SLDPRT`. Chèn A hai lần và B một lần, lưu cả ba file rồi đưa lên PLM. | Tìm được cả ba tài liệu. Ghi ID, mã và revision từ form trước khi thao tác tiếp. |
| 3 | Chạy DL-01 và UI-01 từ dữ liệu vừa tải lên. Sau đó chạy REV-01 và REV-02. | Có ảnh cấu trúc, BOM trước và sau, cùng tên file đã tải để đối chiếu. |
| 4 | Tạo các Part thử riêng cho UI-02, ACL, Check-in và Force Unlock. Dùng một Assembly có ít nhất hai snapshot cho DL-02. | Mỗi ca có dữ liệu ban đầu đúng như mô tả của ca đó. |

Nếu dùng máy chủ Linux hoặc một bản cài Python khác, thay đường dẫn Python theo môi trường. Tại workspace Windows này, mở PowerShell ở `C:\Work\odoo20-Server` và chạy lệnh sau để kiểm tra các ca phía máy chủ.

```powershell
& 'C:/Program Files/Odoo 20.0.20260927/python/python.exe' -X utf8 odoo-bin shell -c config/odoo.conf -d odoo20 --no-http
```

Trong shell, lấy ID theo mã đã đặt và tài khoản theo login. Thay giá trị trong dấu nháy bằng dữ liệu của bạn. Dùng đúng ID tài liệu và revision được in ra khi điền các mẫu bên dưới.

```python
env["ir.attachment"].search_read(
    [("is_plm", "=", True), ("name", "ilike", "CYP-")],
    ["name", "engineering_code", "engineering_revision", "engineering_state"],
)
env["res.users"].search_read([("login", "=", "login-cua-ban")], ["name", "login"])
env["plm.document.history"].search_read(
    [("document_id", "=", ID_TAI_LIEU)], ["version", "event_type", "user_id"],
)
```

## 2. Nâng Revision của Assembly và Part con

### REV-01. Nâng riêng Assembly

Đưa Assembly đến trạng thái cho phép tạo revision mới theo quy trình PLM. Trước khi nâng, mở cấu trúc Assembly và ghi lại ID cùng revision của từng Part đang được tham chiếu. Tạo revision mới cho Assembly rồi mở cả hai revision trên Odoo. Kiểm tra revision mới mang số kế tiếp, revision cũ vẫn tra cứu được, và các Part trên revision mới ban đầu trỏ đúng tới các bản đã ghi nhận. Mở lịch sử Engineering Revision của từng Part để xác nhận thao tác này không sinh thêm revision cho chúng.

| Bước | Thao tác | Kết quả cần thấy |
| --- | --- | --- |
| 1 | Odoo → PLM → Tài liệu → mở `CYP-ASM01` → mở cấu trúc CAD. | Ghi ví dụ Assembly R0 dùng Part A R0 và Part B R0. |
| 2 | Hoàn thành phê duyệt theo quyền được cấp. Tạo revision mới bằng chức năng nâng revision đang dùng. | Assembly có thêm R1. Ghi ID mới. |
| 3 | Mở lại hai revision và kiểm tra lần lượt các dòng tham chiếu. | Cả hai ban đầu dùng đúng Part A R0 và B R0. Lịch sử kỹ thuật của các Part không tăng revision. |

### REV-02. Nâng riêng Part và tạo BOM để đối chiếu

Đồng bộ BOM mẫu trước khi thay đổi Part và lưu ID BOM cùng revision, số lượng của từng dòng. Tạo một revision mới cho Part thứ nhất, lưu thay đổi nhận diện được trên file, rồi cập nhật Assembly bản thảo để nó sử dụng revision Part mới theo luồng CAD/PLM. Mở lại cấu trúc Assembly để xác minh revision Part thực sự được tham chiếu trước khi đồng bộ BOM.

Đồng bộ lại từ Assembly. Kết quả đạt khi BOM mới phản ánh đúng revision Part đang được tham chiếu và số lượng vẫn là hai. BOM trước đó còn tra cứu được bằng ID đã lưu và vẫn giữ revision Part cũ. Tra cứu Engineering Revision của Assembly để xác minh việc nâng riêng Part không tự sinh revision cho Assembly. Nếu có lỗi, ghi rõ lỗi phát sinh ở bước thay tham chiếu, lưu cấu trúc hay đồng bộ BOM.

### REV-03. Revision cũ ở trạng thái Đang sửa đổi

Sau khi tạo revision mới, mở lại revision cũ. Form phải hiện thông báo chỉ dùng để tham chiếu và ẩn các nút lấy Key, mở khóa, Force Unlock, Check-out và Check-in. Gọi các thao tác tương ứng qua RPC trên revision cũ. Máy chủ phải từ chối, giữ nguyên nội dung file và lịch sử. Trên revision mới ở trạng thái Bản thảo, thử lấy Key, Check-out và Check-in bằng người có quyền.

## 3. Tìm kiếm và tải xuống

### DL-01. Tìm kiếm và tải bằng SolidWorks Add-in

Đăng nhập Add-in bằng kỹ sư A. Tìm theo mã của Assembly, chọn bản ghi cần tải trong kết quả và ghi lại revision hiển thị. Tải vào thư mục thử trống. Mở Assembly từ thư mục này và kiểm tra cả hai Part đều mở được, không phải lấy file từ bộ CAD gốc hoặc thư mục tải trước đó. Lặp lại với một Part riêng. Tìm thêm một mã chắc chắn không tồn tại để kiểm tra kết quả rỗng.

Kết quả đạt khi kết quả tìm kiếm nhận diện đúng tài liệu, file tải về mở được và đúng bản ghi đã chọn. Nếu Add-in có lựa chọn revision, chọn thêm revision cũ và đối chiếu bằng một chi tiết hình học dễ nhận ra hoặc mã băm của file gốc đã lưu.

Thực hiện lần lượt Tìm kiếm → chọn đúng dòng theo mã và revision → Tải xuống → mở từ thư mục đích. Ghi lại mã đã tìm, revision đã chọn, danh sách file được tải và kết quả mở Part trong Assembly. Chạy lại với thư mục đích khác khi chuyển sang revision cũ để tránh dùng file đã tải từ ca trước.

### DL-02. Tải snapshot Assembly từ lịch sử trên Odoo Web

Chọn một snapshot cũ của Assembly mà nội dung file gốc khác bản hiện tại. Mở lịch sử file trên form tài liệu, tải đúng dòng đó rồi giải nén vào thư mục trống. Đối chiếu file Assembly trong ZIP với bản gốc tương ứng bằng `Get-FileHash -Algorithm SHA256` hoặc bằng thay đổi hình học đã ghi nhận. Sau đó mở Assembly và kiểm tra các file tham chiếu trong gói.

Kết quả đạt khi file Assembly gốc trong ZIP là nội dung của snapshot đã chọn. Các Part và Sub-Assembly trong gói đi theo cây tham chiếu tại thời điểm tải và quyền đọc của người đang đăng nhập. Kiểm tra thêm một snapshot Part, kết quả tải là file Part có đúng nội dung. Quy ước chi tiết nằm trong [HISTORY_SNAPSHOTS.md](HISTORY_SNAPSHOTS.md).

## 4. Hiển thị số lượng, người giữ Key và trạng thái

### UI-01. Số lượng trong cấu trúc và BOM

Mở các màn hình cấu trúc và BOM của Assembly mẫu. Đối chiếu với số lần chèn trong SolidWorks. Part thứ nhất phải có tổng số lượng hai và Part thứ hai có số lượng một. So sánh theo mã và revision ở từng dòng để phát hiện trường hợp cộng nhầm hai revision của cùng một Part.

### UI-02. Người giữ Key và trạng thái

Mở cùng một tài liệu bản thảo trong hai phiên trình duyệt, lần lượt bằng A và B. Ghi lại thông tin trên danh sách và form khi tài liệu chưa có Key. Cho A lấy Key rồi Check-out. Tải lại hai phiên và xác nhận cả hai đều thấy A là người giữ Key. B chỉ có thể thao tác theo quyền đọc hoặc tham chiếu của mình. Sau Check-in, kiểm tra chỉ báo Check-out đã hết. Sau khi A trả Key, xác nhận thông tin người giữ Key được xóa.

Trên một tài liệu thử khác, đi qua các trạng thái có trong quy trình phê duyệt. So sánh trạng thái trên danh sách và form sau mỗi lần tải lại. Các nút chỉnh sửa phải phản ánh quyền và trạng thái hiện tại, đặc biệt khi tài liệu đã phát hành.

## 5. BUG-PLM-01. Lịch sử chỉ đọc và bảo vệ ở tầng model

### F01. Kiểm thử trên Odoo Web qua Console

Checklist BUG-PLM-01 đến BUG-PLM-03 dùng tài liệu thử có tiền tố `DEV-`. Chuẩn bị `dev_view` (PLM View User), `dev_member` (Project Member), `dev_manager` (Project Manager), `admin` (quản trị viên) và `dev_none` (Internal User ngoài PLM). Cấp quyền đọc PLM cần thiết cho hai vai trò Project và dùng một tài liệu mà các tài khoản PLM được phép xem. Dùng các cửa sổ đăng nhập riêng để mỗi lần gọi chạy đúng phiên của người đang kiểm tra.

1. Đăng nhập bằng `dev_view`, vào PLM → Search CAD Documents rồi mở một tài liệu `DEV-` đã có snapshot. Ghi ID tài liệu. Mở DevTools → Console, dán hàm sau. Dán lại hàm khi đổi cửa sổ hoặc tải lại trang.

   ```javascript
   async function rpc(model, method, args, kwargs = {}) {
     const response = await fetch(`/web/dataset/call_kw/${model}/${method}`, {
       method: "POST",
       headers: { "Content-Type": "application/json" },
       body: JSON.stringify({
         jsonrpc: "2.0", method: "call", id: Date.now(),
         params: { model, method, args, kwargs },
       }),
     });
     const payload = await response.json();
     if (payload.error) {
       throw new Error(`${payload.error.data?.name}: ${payload.error.data?.message ?? payload.error.message}`);
     }
     return payload.result;
   }
   ```

2. Đổi `123` thành ID tài liệu. Chạy dòng `search_read` để lấy ID history, rồi đổi `456` thành ID của một snapshot thử có thật. Chạy từng lệnh riêng vì Console sẽ dừng lệnh hiện tại khi gặp lỗi.

   ```javascript
   var docId = 123, historyId = 456;
   await rpc("plm.document.history", "search_read", [[["document_id", "=", docId]]], { fields: ["version", "event_type", "user_id"] });
   await rpc("plm.document.history", "read", [[historyId]], { fields: ["version"] });
   await rpc("plm.document.history", "create", [[{ document_id: docId, version: "F01-PROBE" }]]);
   await rpc("plm.document.history", "write", [[historyId], { description: "F01-PROBE" }]);
   await rpc("plm.document.history", "unlink", [[historyId]]);
   ```

3. Lặp lại cả năm lệnh bằng `dev_member`, `dev_manager` và `admin`. Ba lệnh ghi phải trả `AccessError` ở cả bốn vai trò. Hai phép đọc trả về snapshot. Dùng `dev_none` chạy riêng `read` và `search_read`, cả hai phải bị từ chối. Nếu bất kỳ lệnh ghi nào thành công, đánh dấu lỗi và dừng dùng snapshot đó cho các phép thử sau.
4. Mở tab lịch sử trên form bằng từng vai trò PLM và xác nhận cùng snapshot hiển thị. Dùng `dev_member` có quyền thao tác, lấy Key → Check-out → Undo → Check-out → Check-in. Kiểm tra Undo giải phóng phiên và snapshot từ Check-in ghi đúng `dev_member`.
5. Trên một Part thử khác, dùng SolidWorks Check-out → sửa file → Check-in có gửi nội dung mới. Đối chiếu log Odoo hoặc trace của Add-in để xác nhận request tới `/plm_document_upload/upload`. Mở history và xác nhận snapshot theo luồng upload/Check-in có nội dung tương ứng và ghi đúng kỹ sư đã thao tác.

### ACL-01. Đọc và ghi theo vai trò

Tạo một snapshot thật bằng tài khoản kỹ sư, mở lịch sử trên form và ghi lại ID của snapshot. Đăng nhập lần lượt bằng người dùng có quyền đọc PLM, kỹ sư A và quản trị viên PLM. Mỗi tài khoản có quyền đọc tài liệu phải mở được lịch sử. Với tài khoản nội bộ ngoài PLM, kiểm tra quyền đọc trực tiếp bằng shell bên dưới. Người không thuộc nhóm PLM áp dụng cho tài liệu thử phải bị từ chối đọc.

Mở Odoo shell với đúng Python và cấu hình mà tiến trình thử sử dụng, theo mẫu `<python> odoo-bin shell -c <cấu-hình-thử> -d <cơ-sở-dữ-liệu-thử>`. Dùng các ID thật trong cơ sở dữ liệu thử để chạy đoạn sau. ID quản trị viên trong danh sách là tài khoản phân quyền thông thường, khác superuser.

```python
from odoo.exceptions import AccessError

snapshot = env["plm.document.history"].browse(ID_SNAPSHOT).exists()
assert snapshot
values = {"document_id": snapshot.document_id.id, "version": "ACL-PROBE"}

class RollbackProbe(Exception):
    pass

def probe(label, operation):
    try:
        with env.cr.savepoint():
            print(label, "CHO PHÉP", operation())
            raise RollbackProbe()
    except AccessError as error:
        print(label, "BỊ CHẶN", error)
    except RollbackProbe:
        pass

for user_id in [ID_NGUOI_DOC_PLM, ID_KY_SU, ID_QUAN_TRI_PLM, ID_NGOAI_PLM]:
    history = snapshot.with_user(user_id)
    probe((user_id, "read"), lambda: history.read(["version"]))
    probe((user_id, "create"), lambda: history.create(values).id)
    probe((user_id, "write"), lambda: history.write({"description": "ACL-PROBE"}))
    probe((user_id, "unlink"), history.unlink)

probe("sudo write", lambda: snapshot.sudo().write({"description": "MODEL-PROBE"}))
probe("sudo unlink", snapshot.sudo().unlink)
```

Kết quả đạt khi các phép đọc đúng theo vai trò, cả bốn tài khoản đều bị chặn tạo, sửa và xóa trực tiếp, và hai phép thử dùng `sudo()` vẫn bị chặn sửa và xóa. Kiểm tra tiếp luồng Check-in hợp lệ bằng tài khoản kỹ sư. Snapshot phải được tạo bởi luồng nghiệp vụ và hiển thị đúng tên người thao tác.

### ACL-02. Dọn dữ liệu CYP

Tạo thêm một tài liệu thử có tiền tố `CYP-`, sinh một snapshot và ghi lại hai ID. Chạy đúng hook cleanup của bộ test nếu môi trường có hook này. Sau đó xác nhận cả tài liệu và snapshot đều không còn. Nếu chỉ thử xóa tài liệu cha trên môi trường thử, ghi kết quả là “Đã kiểm tra xóa dây chuyền”. Ghi “Chưa chạy hook CYP” nếu chưa chạy chính hook. Nếu hook hiện xóa history trực tiếp trước khi xóa tài liệu, cần ghi nhận lỗi tương thích của hook vì bước xóa trực tiếp sẽ bị chặn.

## 6. BUG-PLM-02. Check-in khi chưa Check-out

### Sáu ca a–f qua RPC theo checklist

Dùng hàm `rpc` ở phần F01 trên phiên đăng nhập tương ứng. Đổi `docId` theo từng ca. Trước và sau mỗi lệnh, đối chiếu history bằng `search_read` của F01, tình trạng Check-out trên form hoặc danh sách Check-out. Với ca cần lịch sử trống, tạo tài liệu mới và xác nhận `search_read` trả `[]` trước khi gọi. Có thể mở form để xác nhận việc đọc lịch sử vẫn giữ danh sách trống.

| Ca | Thiết lập và lời gọi | Kết quả đạt |
| --- | --- | --- |
| a | A giữ Key, tài liệu đã có history, A chưa Check-out. A gọi `await rpc("ir.attachment", "action_web_checkin", [[docId]])`. | `UserError` tiếng Việt “Bạn chưa Check-out tài liệu này. Vui lòng Check-out trước khi Check-in.” Không tăng history. |
| b | Tài liệu chưa có history hoặc Check-out. Thử trên hai file riêng. File thứ nhất, người tạo gọi Check-in khi Key còn trống. File thứ hai, B giữ Key nhưng A tạo file, B gọi Check-in. | Cả hai lần thành công, mỗi tài liệu có đúng một snapshot và đúng người thực hiện. |
| c | A tạo file mới, chưa có history, Check-out hoặc Key. B có quyền thao tác tài liệu nhưng không phải người tạo và không giữ Key. B gọi Check-in. | `UserError`. History và Check-out vẫn trống. |
| d | A giữ Key và đang có Check-out của mình. A gọi Check-in. | Thành công và phiên Check-out của A kết thúc. |
| e | A giữ Key và đang Check-out. B gọi `await rpc("ir.attachment", "action_web_checkout", [[docId]])`. | B bị chặn. Phiên của A còn nguyên. |
| f | A giữ Key, gọi `action_web_checkout` hai lần trên cùng file. | Chỉ có một bản ghi Check-out của A. |

Sau sáu ca RPC, chạy lại trực tiếp trên form theo thứ tự Check-out → Undo → Check-out → Check-in. Sau đó thử trên SolidWorks với một Part mới chưa từng Check-out để kiểm tra Check-in lần đầu. Dùng chính Part đó chạy tiếp Check-out → sửa một chi tiết → Check-in, mở lại file và đối chiếu nội dung đã lưu. Ghi kết quả riêng cho RPC, form và SolidWorks.

Nếu cần chẩn đoán qua shell, dùng `env["ir.attachment"].browse(ID_TAI_LIEU).with_user(ID_KY_SU).with_context(lang="vi_VN").action_web_checkin()`. Đối chiếu số dòng history theo `document_id` và các phiên `plm.checkout` theo `documentid`.

## 7. BUG-PLM-03. Nhật ký kiểm toán Force Unlock

| Bước | Thao tác | Kết quả cần thấy |
| --- | --- | --- |
| 1 | A mở Part bản thảo, lấy Key và Check-out. Ghi ID của snapshot gần nhất. | Form hiển thị A giữ Key và phiên Check-out còn hiệu lực. |
| 2 | B mở cùng form và thử Force Unlock. | B bị từ chối, phiên Check-out của A và lịch sử giữ nguyên. |
| 3 | Quản trị viên chọn Buộc mở khóa, để trống lý do rồi bấm Xác nhận. Sau đó nhập lý do và xác nhận lại. | Wizard chặn lần bỏ trống, phiên Check-out của A vẫn còn. Lần có lý do tạo đúng một dòng Force Unlock, ghi quản trị viên, A, lý do và thời điểm. |
| 4 | A thử Check-in khi chưa lấy lại Key. Sau đó lấy lại Key, Check-out, thay nội dung rồi Check-in hợp lệ. | Lần đầu bị từ chối. Lần hợp lệ tạo snapshot kế tiếp theo số của snapshot đã ghi tại bước 1. |

Để kiểm tra Force Unlock không nhập lý do ở máy chủ, dùng phiên `admin` và Console. Chạy khi A vẫn giữ Key và đang Check-out, trước khi xác nhận Force Unlock có lý do. Dùng `docId` của ca này.

```javascript
var action = await rpc("ir.attachment", "action_force_unlock", [[docId]]);
var wizardContext = action.context;
var wizardId = await rpc("plm.transfer.key.wizard", "create",
  [[{ document_id: docId, transfer_type_admin: "release", reason: "   " }]], { context: wizardContext });
await rpc("plm.transfer.key.wizard", "action_confirm_transfer", [[wizardId]],
  { context: wizardContext });
```

Kết quả đạt khi máy chủ trả UserError yêu cầu nhập lý do. Phiên Check-out của A vẫn còn, Key và lịch sử giữ nguyên. Thử lại với lý do rỗng hoặc bỏ hẳn trường `reason` để xác nhận máy chủ cũng từ chối. Bằng phiên B không có quyền quản trị, thử `await rpc("ir.attachment", "action_force_unlock", [[docId]])` và xác nhận máy chủ từ chối. Sau Force Unlock thành công bằng admin, kiểm tra thêm chatter có thông báo và đọc đúng dòng mới bằng `search_read`, với các trường `event_type`, `user_id`, `previous_key_holder_id`, `description`, `create_date`. Cuối cùng tải một snapshot có trước Force Unlock và dùng Khôi phục phiên bản trên tài liệu thử. Nội dung tải và nội dung sau khôi phục phải khớp snapshot đã chọn. Dòng Force Unlock không có thao tác tải hoặc khôi phục file.

Dùng tài liệu bản thảo có snapshot, để A giữ Key và Check-out. Ghi lại ID các dòng lịch sử. Thử bằng B để xác nhận B không có quyền Force Unlock. Sau đó đăng nhập quản trị viên PLM và mở Force Unlock. Dùng cùng phiên Check-out cho lượt để trống và lượt nhập lý do. Chỉ lượt có lý do được giải phóng phiên và sinh đúng một sự kiện Force Unlock.

Nhập một lý do nhận diện được, ví dụ “Kiểm thử Sprint 5, giải phóng khóa của A”, rồi xác nhận. Kết quả đạt khi khóa đã được giải phóng, phiên Check-out cũ không còn và có đúng một dòng mới loại Force Unlock. Dòng này phải ghi người thao tác là quản trị viên, người giữ Key trước đó là A, lý do khớp với nội dung nhập và thời điểm khớp lần xác nhận. Kiểm tra cả khi quản trị viên là người đang giữ Key và dùng thao tác Force Unlock từ bản ghi Check-out. Nếu thử Unlock tự nguyện, dùng ca riêng.

Xác nhận dòng Force Unlock không có file tải và không làm nhảy số snapshot. Thử A gửi Check-in từ phiên đã bị giải phóng, trước khi A lấy lại Key hoặc Check-out lại. Máy chủ phải từ chối và nội dung đang lưu không thay đổi. Sau đó dùng một Check-in hợp lệ để xác nhận snapshot kế tiếp tiếp tục dãy số của snapshot trước khi Force Unlock.

## 8. Kết luận nghiệm thu

Đánh dấu “Đạt” khi từng bước bắt buộc có kết quả đúng và có bằng chứng. Với lỗi, ghi thao tác cuối cùng đã thực hiện, tài khoản, ID tài liệu, kết quả mong đợi và kết quả thực tế. Tách kết quả Odoo Web, Odoo shell và SolidWorks Add-in để biết chính xác luồng nào đã được kiểm tra. Sau khi lưu bằng chứng, dọn các tài liệu thử bằng luồng xóa tài liệu thuộc môi trường thử.

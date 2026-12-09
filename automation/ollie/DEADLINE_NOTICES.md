# Thông báo nhóm và lịch nhắc deadline

Nghĩa đăng thông báo trong nhóm AE CÂY KHẾ CHUA đã được đối chiếu. Bot chỉ lấy
thông báo từ tài khoản Nghĩa trong nhóm này; thành viên khác không tự tạo lịch
cho cả Team. Nội dung và deadline được lưu trong kho riêng đã mã hóa của bộ
nhắc việc; không cần nhập lại vào dashboard.

## Cách sử dụng

1. Đăng thông báo gồm nội dung việc và một deadline rõ ràng.
2. Có thể @Ollie_MT để nhận xác nhận ngay; thông báo không @bot được lấy qua
   đợt quét lịch sử nhóm, giữ thời điểm đăng gốc để tính lượt nhắc đầu.
3. Lịch 08:00 giờ Việt Nam bắt đầu từ sáng hôm sau, chỉ gửi riêng Trainer
   được phân công và Nghĩa. Thông báo cho cả Team được giao cho 13 Trainer.
4. Mỗi người nhận **một tin tổng hợp deadline mỗi ngày**, gồm tất cả việc còn
   cần nhắc của riêng người đó. Hai việc cùng ngày được gom chung, đánh số
   **1, 2, 3…** theo deadline gần nhất; nếu cùng deadline dùng thời điểm đăng.
   Nghĩa nhận một bản tổng hợp các việc của Team, mỗi việc chỉ xuất hiện một lần.
   Lời nhắc KPI vẫn là bản tin riêng.
5. Từng mục chỉ giữ nội dung công việc, **Hạn**, **Lưu ý** nếu có và link bấm
   mở. Link chỉ rút gọn chữ hiển thị; URL đầy đủ, số lượng, yêu cầu bắt buộc và
   ID/mật mã họp được giữ nguyên. Lời chào/kết thư lặp lại được bỏ. Việc rút gọn
   chạy tại chỗ, không đưa nội dung thông báo đến mô hình AI hay dịch vụ ngoài.
6. Trainer nhắn `hoàn thành CV-1` để dừng nhắc phần của mình; Nghĩa có thể
   `đổi hạn CV-1 21/10/2026 17:00`, `hủy CV-1`, hoặc `hoàn thành CV-1` cho cả Team.

Mẫu hiển thị:

```text
Xin chào Đô!
🌟 Một câu động viên thay đổi mỗi ngày.

📌 Việc cần hoàn thành:

1. Nộp 2 video A7 Pro
⏰ Hạn: 17:00 · 25/10/2026
📝 Lưu ý: Giữ tên file theo mẫu
[Link]

2. Điền báo cáo tuần
⏰ Hạn: 18:00 · 25/10/2026
[Link]
```

Số 1, 2 là thứ tự hiển thị trong bản nhắc; mã CV của công việc không thay đổi.
Nhắn `danh sách` để tra mã CV khi cần hoàn thành/đổi hạn/hủy.

Ví dụ:

```text
📢 THÔNG BÁO
Mỗi Trainer nộp 2 video Unbox A7 Pro.
Deadline: 20/10/2026 17:00
```

Các cách khác được nhận:

```text
Mỗi Trainer nộp 2 video trước 17h ngày 20/10/2026.
Hạn cuối: 2026-10-20
Thời gian hoàn thành: 20/10/2026 17:00
```

Deadline chỉ có ngày dùng 23:59 ngày đó. Buổi họp cần giờ rõ ràng. Bot không
đổi “ngày mai” khi mâu thuẫn với ngày ghi rõ; thông báo
thiếu hoặc có nhiều deadline cần bổ sung/tách từng việc để được tạo lịch.

Ngày/tháng viết gọn như `Deadline: 22h ngày 25.10` dùng năm của thời điểm
đăng tin gốc, khi ngày đó nằm từ hôm đăng đến 90 ngày tiếp theo. Riêng tháng
12 sang tháng 1 dùng năm kế tiếp. Ngày đã qua, quá xa hoặc không hợp lệ cần
ghi đủ năm; bot không đổi thông báo cũ thành lịch mới khi quét lại. Cụm rõ
giờ/ngày như `Lăng kính Find X10 — 22h ngày 25.10` cũng được nhận.

## Vận hành

GitHub Actions đặt lịch chính 08:00 và có lượt khởi động trước lúc 07:55, đọc
thông báo rồi đợi đến 08:00 trước khi gửi. Lượt quét nhóm và các lượt kiểm tra
buổi sáng hỗ trợ gửi bù; sổ gửi mã hóa giữ các tin đã được DingTalk tiếp nhận,
không tự gửi lại kết quả không rõ. GitHub có thể xếp hàng hoặc trễ lịch; lịch
08:00 không phải cam kết gửi chính xác từng giây. Phần Stream nhận thông báo
có @bot khi môi trường bot đang chạy; lượt quét nhóm hoạt động độc lập.

Tin nhắc dừng khi hoàn thành, bị hủy hoặc qua deadline. Không tạo tin nhắc
deadline trống khi không còn việc đến lượt cần nhắc. Những thông báo chưa đủ
ngày giờ không được coi là đã tạo lịch. Các nguồn dữ liệu/Secrets, dashboard
và nội dung KPI không đổi theo chính sách nhắc deadline này.

## Deadline chiến dịch trên Home

Lịch chiến dịch được đọc từ hậu tố ngày trong tên chiến dịch của dashboard,
bao gồm lịch kéo từ tháng 12 sang tháng 1. Từ 3 ngày trước hạn đến hết ngày
deadline theo Asia/Saigon, Ollie thêm phần **Chiến dịch cận deadline** vào
chính bản KPI riêng hằng ngày lúc 08:00 của từng Trainer.

Không tạo thêm người nhận, loại tin nhắn hay lượt gửi. Sổ xác nhận KPI hiện
có tiếp tục bảo vệ tin đã được tiếp nhận và kết quả chưa rõ. Ngày thiếu hoặc
không hợp lệ không được suy đoán thành deadline. Chiến dịch đã đánh dấu hoàn
thành, tiến độ đã đạt đủ Target, hoặc xác nhận không có Target được giao thì
không nhắc lại.

Tiến độ lấy đúng ID chiến dịch và Trainer. Workshop đối tác ghi rõ số liệu
chung khu vực. Khi hai chiến dịch Workshop nội bộ đang dùng tổng tháng nhưng
chưa có nguồn riêng, lời nhắc chỉ ghi **chưa có đủ Target/kết quả riêng**.
Lỗi đọc kỳ trước không biến thành số 0 và không thay thế KPI kỳ đang xem.

Đẩy thay đổi mã nguồn không kích hoạt gửi bù KPI. Phần bổ sung có hiệu lực
trong các lượt KPI được lịch hiện có chạy tiếp theo; không đổi Secrets, giờ
gửi, nhánh sổ gửi hoặc dữ liệu chiến dịch.

Lượt xem thử do Nghĩa yêu cầu dùng một push riêng chỉ thay
`campaign-preview-trigger.json`, được kiểm tra phạm vi commit, thời hạn yêu
cầu và chỉ chấp nhận lần chạy đầu. Job xem thử chỉ gửi một tin riêng tới tài
khoản leader đã có trong cấu hình; job KPI thông thường được bỏ qua ở lượt
này. Job không khôi phục/ghi sổ KPI, không gửi Trainer hoặc nhóm, và chỉ báo
được tiếp nhận khi DingTalk trả mã xác nhận. Kết quả chưa rõ không tự thử lại.



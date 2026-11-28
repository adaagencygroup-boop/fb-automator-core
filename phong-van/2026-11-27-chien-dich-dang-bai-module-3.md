# Chiến dịch đăng bài nhiều khung giờ (Module 3 – Đăng bài viết Facebook): ghi chép phỏng vấn
Ngày: 2026-11-27 · Mục tiêu: chốt đủ yêu cầu để làm tính năng tạo/quản lý chiến dịch đăng bài nhiều khung giờ cho Module 3 trước khi code.
Trạng thái: xong — không còn việc bỏ ngỏ. Lần sau: lên kế hoạch code (xác nhận nhanh các đề xuất đưa kèm ở cuối file).

## Đã chốt từ trước buổi phỏng vấn (trong cuộc trò chuyện)
- Nhiều khung giờ, **chỉ trong ngày hiện tại**, không lặp sang ngày khác.
- Mọi khung giờ dùng **cùng danh sách nick**, mỗi khung mỗi nick đăng **một bài mới**.
- Nội dung AI: khi thực hiện thì **tạo đủ hết số bài + ảnh ngay**; đến giờ thì đăng. Chữ và ảnh **có thể trộn** với nhau
  (module nuôi acc), chỉ cần **không đăng trùng nội dung, không trùng ảnh**.
- Khung bị lỡ (backend tắt đúng giờ): **bỏ qua, ghi "bị lỡ"**; trong Quản lý chiến dịch có nút **chạy lại** cho khung bị lỡ.
- Yêu cầu bổ sung (người dùng dán vào):
  - Thêm **tự nhập nội dung và ảnh**: ô text có 2 tuỳ chọn **1 nội dung** hoặc **nhiều nội dung** (khi đăng các nick chọn
    ngẫu nhiên, không trùng nhau); tương tự khi tải lên nhiều ảnh.
  - Thêm được **nhiều khung giờ**.
  - Thêm **tạo và quản lý chiến dịch**: chạy/dừng, xem, chỉnh sửa, xoá; AI gen bài mới, ảnh mới, hoặc **xáo trộn** nội
    dung đăng nếu nhập thủ công.
- Tham khảo: cách lưu chiến dịch của Spam Group (chiến dịch → lượt chạy kèm config_json → kết quả từng tác vụ).

## Trọng tâm buổi phỏng vấn
Người dùng thu hẹp chủ đề: **phần tự chọn (tự nhập) nội dung khi đăng bài trong Module 3**.

## Tóm tắt các quyết định
- Giao diện tự nhập: **1 ô input hiện tất cả nội dung đăng, gồm cả text và ảnh**; các text cách nhau bởi **một dòng
  trống** (người dùng nói: "mỗi text được cách nhau bởi 1 khoảng trắng dưới"). → xem Câu 1.
  - ⚠️ Đã thay bằng Câu 2: **tách bài bằng một dòng riêng `---`**, không dùng dòng trống (để bài có nhiều đoạn không bị cắt).
- Ảnh: **một kho ảnh chung** dưới ô nhập, ảnh không gắn với bài nào; lúc đăng ghép ngẫu nhiên bài + ảnh, không trùng. → Câu 3.
- **Giữ nút chọn "1 nội dung / nhiều nội dung"**: 1 nội dung = cả ô là 1 bài (không tách `---`), mọi nick đăng cùng bài;
  nhiều nội dung = tách theo `---`, mỗi nick lấy ngẫu nhiên không trùng, hiện dòng đếm "Đã nhận X bài". → Câu 4.
- Chế độ ảnh có **3 lựa chọn**: Không ảnh (mặc định) / 1 ảnh (mọi nick dùng chung) / Nhiều ảnh (lấy ngẫu nhiên từ kho,
  hai nick không dùng chung một ảnh). → Câu 5.
- Chế độ Nhiều ảnh: người dùng chọn **khoảng số ảnh mỗi bài "từ … đến …" (1–3)**, mỗi bài lấy ngẫu nhiên trong khoảng;
  **mặc định từ 1 đến 1**. → Câu 6.
- Kho không đủ (ít hơn số nick × số khung): **cho phép dùng lại** theo 2 luật — cùng một khung giờ hai nick không trùng
  bài/ảnh; một nick không bao giờ đăng lại bài/ảnh nó đã đăng. Chỉ **chặn khi kho ít hơn số nick**; đủ số nick nhưng
  chưa đủ nick × khung thì cho tạo kèm cảnh báo. Áp dụng cho cả bài lẫn ảnh. → Câu 7.
- AI và tự nhập **dùng chung một ô**: AI sinh xong đổ bài vào chính ô nhập (cách nhau `---`), ảnh AI tìm được vào kho ảnh
  chung; người dùng sửa/thêm/xoá trong ô rồi chạy. **Thay thế Khu vực Xem trước theo từng nick hiện tại.** → Câu 8.
- Số bài AI sinh: **có ô nhập số lượng**, mặc định điền sẵn **số nick × số khung giờ**; ảnh AI tìm theo đúng số bài đó,
  mỗi bài một ảnh. → Câu 9.
- Ô đã có bài mà sinh AI tiếp: **thêm vào cuối** (bài cũ giữ nguyên, ảnh mới thêm vào kho), kèm nút **"Xoá tất cả"**;
  AI đổ bài vào thì **tự chuyển sang chế độ "Nhiều nội dung"**. → Câu 10.
- Chưa tạo chiến dịch mà rời/tải lại trang: **tự lưu nháp vào DB** (ô nhập + kho ảnh), tạo chiến dịch xong thì xoá nháp;
  **bỏ modal "Rời đi"**. → Câu 11.
- Sửa nội dung chiến dịch đã tạo: mở lại **đúng ô nhập + kho ảnh**, sửa/thêm/xoá thoải mái; thay đổi chỉ áp dụng cho
  **khung chưa chạy**; bài đã đăng giữ nguyên văn trong Lịch sử. → Câu 12.
- Kiểm tra ô nhập: **tự dọn và báo lại** — bỏ bài rỗng, gộp bài giống hệt nhau, hiện "Đã nhận X bài (bỏ … bài rỗng,
  gộp … bài trùng)". → Câu 13.
- Phạm vi: **chỉ làm Status trước**; DB chiến dịch có sẵn cột loại bài để sau thêm Reels/Story (phần nhiều khung giờ).
  → Câu 14 (trả lời Câu 1).
- Đăng bài: **không hẹn giờ thì đăng ngay** (như hiện tại); **có hẹn giờ thì chuyển thành chiến dịch**. → Câu 15.
  - Lượt đăng ngay **không lưu thành chiến dịch**, chỉ xem trong Lịch sử đăng bài. → Câu 17.
- Màn Quản lý chiến dịch: **tạm thời làm giống bên Spam Group** (danh sách, xem chi tiết, chạy lại, xoá). → Câu 15.
  - ⚠️ Có thể mâu thuẫn với yêu cầu trước (chạy/dừng, chỉnh sửa, chạy lại khung bị lỡ; Câu 12 sửa nội dung) vì Spam Group
    không có các nút đó → đang hỏi ở Câu 16.
  - ✅ Đã giải ở Câu 16: **giao diện giống Spam Group** (bố cục, bộ lọc, bảng, modal chi tiết) nhưng **thêm nút Dừng**
    (huỷ các khung chưa chạy), **Chỉnh sửa**, và **Chạy lại khung bị lỡ** trong modal chi tiết.
- Chọn khung giờ (Câu 18):
  - Danh sách giờ HH:mm, nút **"+ Thêm khung giờ"**, nút × xoá từng giờ (thay ô giờ đơn hiện tại).
  - Mỗi giờ **sau hiện tại ≥ 5 phút**, **chỉ trong hôm nay**; **không cho trùng**; **tự sắp xếp** sớm → muộn.
  - Hai khung quá sát: **cảnh báo, không chặn** (ước tính thời gian chạy 1 khung theo số nick, số luồng, delay; mỗi lúc
    chỉ chạy được 1 khung).
  - **Tối đa 24 khung** / chiến dịch.
- Đăng ngay **lấy bài từ ô chung + kho ảnh** (mỗi nick một bài theo luật không trùng). → Câu 19.
- Đăng ngay xong **không xoá nháp**. → Câu 19.
- Chế độ **"1 nội dung" hoặc "1 ảnh" + nhiều khung giờ: chặn** (vì một nick sẽ đăng lại đúng bài/ảnh đó). → Câu 19.
- Tạo chiến dịch xong **vẫn đăng ngay được bài khác** (khung chờ nằm trong DB, runner rảnh). Khi trùng thời điểm
  (runner mỗi lúc chạy 1 lượt) → Câu 20:
  - Đang đăng ngay mà đến giờ một khung → khung **xếp hàng chờ**, chạy sau, ghi log "trễ do đang đăng ngay".
  - Khung đang chạy mà bấm Đăng ngay → **chặn**, báo chiến dịch/khung nào đang chạy, dự kiến xong lúc nào.
  - Khung đang chạy → trang Đăng Status **vẫn hiện màn soạn bài** (Đăng ngay bị khoá kèm lý do) + link "Xem tiến trình"
    sang Quản lý chiến dịch; không tự nhảy sang màn tiến trình.
- **Không chặn trùng giữa đăng ngay và chiến dịch**: luật "một nick không đăng lại" chỉ tính trong từng chiến dịch. → Câu 20.

## Các câu hỏi
### Câu 1 · Phạm vi loại bài
- Hỏi: tính năng chiến dịch áp dụng cho Status, hay cả Reels/Story?
- Đã chốt: chưa trả lời — người dùng chuyển trọng tâm sang phần tự nhập nội dung. Mô tả của họ: "giờ hiện tại sẽ có 1 ô
  input hiện tất cả nội dung đăng gồm text và ảnh mỗi text được cách nhau bởi 1 khoảng trắng dưới".
- Đề xuất, chưa chốt: làm Status trước, Reels/Story để sau.
- Còn bỏ ngỏ: phạm vi Status / Reels / Story → người dùng. ⚠️ Đã trả lời ở Câu 14: chỉ Status trước.

### Câu 2 · Cách tách các bài trong ô nhập
- Hỏi: bài Facebook có nhiều đoạn (giữa đoạn là dòng trống), vậy tách bài bằng gì? A. dòng trống (mỗi bài 1 đoạn) /
  B. dòng riêng ký hiệu `---` / C. mỗi bài một ô riêng + nút "Thêm nội dung".
- Đã chốt: **B, dùng `---`**. Thay cho cách "cách nhau bởi dòng trống" ở Câu 1.
- Đề xuất, chưa chốt: —
- Còn bỏ ngỏ: —

### Câu 3 · Ảnh nằm ở đâu, gắn với bài thế nào
- Hỏi: A. kho ảnh chung dưới ô nhập, ghép ngẫu nhiên / B. mỗi bài có ảnh riêng / C. kết hợp cả hai.
- Đã chốt: **A, kho ảnh chung**.
- Đề xuất, chưa chốt: —
- Còn bỏ ngỏ: —

### Câu 4 · Nút "1 nội dung / nhiều nội dung"
- Hỏi: đã tách bằng `---` thì còn cần nút chọn không? A. giữ nút / B. bỏ nút, tự nhận biết theo `---`.
- Đã chốt: **A, giữ nút chọn**. 1 nội dung: cả ô là 1 bài, mọi nick đăng cùng bài. Nhiều nội dung: tách theo `---`,
  mỗi nick lấy ngẫu nhiên không trùng.
- Đề xuất, chưa chốt: hiện dòng đếm "Đã nhận X bài" ở chế độ nhiều nội dung (đưa kèm đề xuất, người dùng chọn A không phản đối).
- Còn bỏ ngỏ: —

### Câu 5 · Chế độ ảnh
- Hỏi: kho ảnh có những lựa chọn nào? Không ảnh / 1 ảnh dùng chung / Nhiều ảnh (ngẫu nhiên, không trùng giữa các nick).
- Đã chốt: **đồng ý cả 3 lựa chọn**, mặc định "Không ảnh" (theo đề xuất).
- Đề xuất, chưa chốt: —
- Còn bỏ ngỏ: —

### Câu 6 · Số ảnh mỗi bài (chế độ Nhiều ảnh)
- Hỏi: A. luôn 1 ảnh / B. số cố định 1–3 / C. khoảng "từ … đến …" 1–3, ngẫu nhiên mỗi bài.
- Đã chốt: **C, mặc định từ 1 đến 1**.
- Đề xuất, chưa chốt: —
- Còn bỏ ngỏ: —

### Câu 7 · Kho không đủ bài / ảnh
- Hỏi: ví dụ 10 nick × 3 khung = 30 lượt, chỉ có 12 bài, 15 ảnh. A. chặn, mỗi bài/ảnh dùng 1 lần / B. cho dùng lại theo
  2 luật, chỉ chặn khi kho < số nick / C. không chặn gì.
- Đã chốt: **B, cho phép dùng lại**. Áp dụng cho cả bài lẫn ảnh (người dùng không yêu cầu tách riêng).
- Đề xuất, chưa chốt: —
- Còn bỏ ngỏ: —

### Câu 8 · Ô tự nhập và AI
- Hỏi: A. hai tab riêng "AI tạo" / "Tự nhập" / B. dùng chung một ô, AI đổ bài vào ô (cách `---`), ảnh vào kho chung /
  C. giữ AI như cũ + ô tự nhập riêng, trộn khi đăng.
- Đã chốt: **B, dùng chung một ô**. Khu vực Xem trước theo từng nick hiện tại sẽ được thay bằng ô này.
- Đề xuất, chưa chốt: —
- Còn bỏ ngỏ: —

### Câu 9 · AI sinh bao nhiêu bài
- Hỏi: A. tự tính = nick × khung / B. tự tính = số nick / C. ô nhập số lượng.
- Đã chốt: **C, mặc định số nick × số khung**.
- Đề xuất, chưa chốt: ảnh AI tìm theo đúng số bài, mỗi bài một ảnh (đưa kèm đề xuất, người dùng không phản đối).
- Còn bỏ ngỏ: —

### Câu 10 · Ô đã có bài thì AI làm gì
- Hỏi: A. thêm vào cuối / B. thay hết / C. hỏi lại mỗi lần.
- Đã chốt: **A, thêm vào cuối**.
- Đề xuất, chưa chốt: nút "Xoá tất cả" cạnh ô; tự chuyển sang "Nhiều nội dung" khi AI đổ bài (đưa kèm đề xuất, người dùng không phản đối).
- Còn bỏ ngỏ: —

### Câu 11 · Rời trang khi chưa tạo chiến dịch
- Hỏi: A. tự lưu nháp vào DB, bỏ modal "Rời đi" / B. không lưu, giữ modal / C. lưu tạm trên trình duyệt như Spam Group.
- Đã chốt: **A, tự lưu nháp vào DB**. Tạo chiến dịch xong thì xoá nháp; không cần modal "Rời đi".
- Đề xuất, chưa chốt: —
- Còn bỏ ngỏ: —

### Câu 12 · Sửa nội dung sau khi đã tạo chiến dịch
- Hỏi: A. mở lại ô + kho ảnh, sửa thoải mái, áp dụng cho khung chưa chạy / B. khoá bài đã dùng / C. không cho sửa nội dung.
- Đã chốt: **A, sửa thoải mái**.
- Đề xuất, chưa chốt: khoá nút Chỉnh sửa khi có khung **đang chạy** (đưa kèm đề xuất, người dùng không phản đối — nên xác nhận lại).
- Còn bỏ ngỏ: —

### Câu 13 · Kiểm tra nội dung trong ô
- Hỏi: A. tự dọn (bỏ bài rỗng, gộp bài trùng) và báo lại / B. chặn, bắt tự sửa / C. không kiểm tra.
- Đã chốt: **A, tự dọn và báo lại**.
- Đề xuất, chưa chốt: bài dài quá giới hạn Facebook (~63.000 ký tự) thì **chặn** và chỉ ra bài số mấy (đưa kèm đề xuất, người dùng không phản đối).
- Còn bỏ ngỏ: —

### Câu 14 · Phạm vi (trả lời Câu 1)
- Hỏi: A. chỉ Status / B. cả Status, Reels, Story (Reels/Story dùng video từ thư mục, không dùng ô nhập + kho ảnh).
- Đã chốt: **A, chỉ làm Status trước**.
- Đề xuất, chưa chốt: thiết kế DB chiến dịch có sẵn cột loại bài để sau thêm Reels/Story.
- Còn bỏ ngỏ: —

### Câu 15 · Còn gì chưa hỏi (Đăng ngay, khung giờ, màn Quản lý)
- Hỏi: còn nhánh nào cần chốt — nút Đăng ngay, chọn khung giờ, màn Quản lý chiến dịch?
- Đã chốt (nguyên lời): "đăng bài nếu không hẹn giờ thì đăng ngày còn hẹn giờ sẽ cho sang chiến dịch màn quản lý thì
  tạm thời để giống bên quét spam group".
  - Không hẹn giờ → đăng ngay. Có hẹn giờ → thành chiến dịch.
  - Màn Quản lý chiến dịch tạm thời giống Spam Group.
- Đề xuất, chưa chốt: —
- Còn bỏ ngỏ: lượt đăng ngay có được lưu thành bản ghi trong Quản lý chiến dịch không (bên Spam Group thì mọi lần chạy đều
  lưu) → người dùng. Cách chọn khung giờ chưa hỏi.

### Câu 16 · "Giống Spam Group" có thiếu nút không
- Hỏi: Spam Group chỉ có xem/chạy lại/xoá/xuất CSV, không có Dừng, Chỉnh sửa, Chạy lại khung lỡ. A. giao diện giống + thêm
  các nút đó / B. giống hệt, để sau.
- Đã chốt: **A, giao diện giống nhưng thêm nút** (Dừng, Chỉnh sửa, Chạy lại khung bị lỡ).
- Đề xuất, chưa chốt: —
- Còn bỏ ngỏ: —

### Câu 17 · Lượt đăng ngay có vào Quản lý chiến dịch không
- Hỏi: A. không lưu thành chiến dịch, chỉ có trong Lịch sử / B. lưu thành chiến dịch 1 khung chạy ngay (như Spam Group).
- Đã chốt: **A, không lưu thành chiến dịch**.
- Đề xuất, chưa chốt: —
- Còn bỏ ngỏ: —

### Câu 18 · Chọn khung giờ
- Hỏi: trọn gói đề xuất — danh sách giờ + nút thêm/xoá; ≥ 5 phút sau hiện tại, chỉ hôm nay; không trùng, tự sắp xếp;
  khung quá sát thì cảnh báo không chặn; tối đa 24 khung.
- Đã chốt: **đồng ý, dùng như đề xuất**.
- Đề xuất, chưa chốt: —
- Còn bỏ ngỏ: —

### Câu 19 · Ba điểm vướng sau rà soát
- Hỏi: (1) Đăng ngay có lấy bài từ ô chung + kho ảnh không? (2) Đăng ngay xong có xoá nháp không? (3) Chế độ "1 nội dung"/
  "1 ảnh" + nhiều khung giờ: chặn hay cho ngoại lệ?
- Đã chốt (nguyên lời): "có, không xoá nháp, chặn tổ hợp đó".
  - (1) **Có**. (2) **Không xoá nháp**. (3) **Chặn tổ hợp đó**.
- Đề xuất, chưa chốt: —
- Còn bỏ ngỏ: —

### Câu 20 · Tạo chiến dịch xong có đăng ngay cái khác được không (người dùng hỏi thêm khi lên kế hoạch)
- Hỏi: được (runner rảnh khi khung còn chờ). Đề xuất 3 cách xử lý khi trùng thời điểm: khung xếp hàng sau đăng ngay;
  chặn đăng ngay khi khung đang chạy; trang Đăng Status vẫn hiện màn soạn bài khi khung chạy. Có chặn trùng nội dung giữa
  đăng ngay và chiến dịch không?
- Đã chốt (nguyên lời): "đồng ý cả 3, không cần chặn trùng".
- Đề xuất, chưa chốt: —
- Còn bỏ ngỏ: —

## Rà soát cuối buổi (mâu thuẫn / còn thiếu — chưa tự quyết thay người dùng)
1. **"Tạo đủ hết số bài" (trước phỏng vấn) ↔ Câu 9**: nay AI sinh theo ô số lượng (mặc định nick × khung), người dùng
   giảm được. Câu 9 thay cho ý cũ.
2. **"Không trùng nhau" (yêu cầu dán vào) ↔ Câu 7**: nay cho dùng lại giữa các nick ở khung khác nhau. Câu 7 làm rõ ý cũ.
3. **Đăng ngay (không hẹn giờ) có dùng ô nhập chung + kho ảnh không?** Câu 8 thay Khu vực Xem trước theo từng nick,
   nên mặc định hiểu là đăng ngay cũng lấy bài từ ô chung, mỗi nick một bài theo luật không trùng → **cần xác nhận**.
4. **Nháp DB (Câu 11) với đăng ngay**: đăng ngay xong có xoá nháp không? → **cần xác nhận**.
5. **Chế độ "1 nội dung" + nhiều khung giờ**: mọi nick đăng cùng 1 bài ở **mọi khung** → một nick sẽ đăng lại đúng bài
   đó nhiều lần, trái luật "một nick không bao giờ đăng lại" (Câu 7). Cần chọn: chặn hẹn nhiều khung khi ở chế độ
   1 nội dung, hay cho phép (ngoại lệ) → **cần xác nhận**. Chế độ "1 ảnh" có cùng vấn đề.
6. **Việc đã làm trước buổi phỏng vấn sẽ bị thay**: tự tick nick có draft + modal "Rời đi" (đầu cuộc trò chuyện) gắn với
   Khu vực Xem trước theo từng nick — sẽ bỏ khi làm Câu 8 và Câu 11.

## Đề xuất đã đưa kèm, người dùng không phản đối (nên xác nhận khi lên kế hoạch)
- Dòng đếm "Đã nhận X bài" (Câu 4).
- Ảnh AI: mỗi bài một ảnh (Câu 9).
- Nút "Xoá tất cả"; tự chuyển "Nhiều nội dung" khi AI đổ bài (Câu 10).
- Khoá Chỉnh sửa khi có khung đang chạy (Câu 12).
- Chặn bài dài quá ~63.000 ký tự, chỉ ra bài số mấy (Câu 13).
- DB chiến dịch có cột loại bài để sau thêm Reels/Story (Câu 14).

## Việc còn bỏ ngỏ
- ~~Phạm vi: chỉ Status hay cả Reels/Story → người dùng~~ (đã chốt ở Câu 14: chỉ Status trước)
- ~~Lượt đăng ngay (không hẹn giờ) có lưu vào Quản lý chiến dịch không → người dùng~~ (đã chốt ở Câu 17: không)
- ~~Cách chọn khung giờ → người dùng~~ (đã chốt ở Câu 18)
- ~~Đăng ngay có dùng ô nhập chung + kho ảnh không~~ (Câu 19: có)
- ~~Đăng ngay xong có xoá nháp không~~ (Câu 19: không xoá)
- ~~Chế độ "1 nội dung" / "1 ảnh" khi hẹn nhiều khung giờ~~ (Câu 19: chặn)
- Không còn việc bỏ ngỏ. Chỉ còn xác nhận các đề xuất ở mục trên khi lên kế hoạch.

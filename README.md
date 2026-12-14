# GSP-6 Pro cho Linux

App không chính thức để đọc và cài đặt data logger nhiệt độ, độ ẩm
**Elitech GSP-6 Pro** trên Linux. Không phải sản phẩm của Elitech.

> [!WARNING]
> **Chưa thử với máy thật.** Giao thức được lấy từ code của ElitechLog 8.0.6.4
> (xem [docs/protocol.md](docs/protocol.md)) và mới chỉ chạy với máy giả lập.
> **Đổi cài đặt sẽ xoá dữ liệu trong máy đo.** Tự chịu rủi ro khi dùng.

![Màn hình tổng quan (dữ liệu giả lập)](docs/images/tong-quan.png)

## Cài đặt

Dùng được trên Ubuntu 22.04, Debian 12, Mint 21 trở lên (mới chạy thử trên
Ubuntu 22.04).

```sh
sudo apt install git
git clone https://github.com/vonam007/elitech-driver.git
cd elitech-driver
packaging/build-deb.sh
sudo apt install ./dist/gsp6pro_0.3.2_all.deb
```

Gỡ ra: `sudo apt remove gsp6pro`.

Muốn xem thử khi chưa có máy: `gsp6 --demo`.

## Cách xài

### 1. Lấy dữ liệu từ máy

1. Mở **GSP-6 Pro** trong menu ứng dụng (hoặc gõ `gsp6`).
2. Cắm máy bằng cáp USB truyền dữ liệu. App tự tải; nếu không thấy gì thì bấm **Tải lại**.
3. Đợi thanh tiến trình chạy xong. Dữ liệu được tự lưu vào **Lịch sử**.

Cắm máy và tải dữ liệu chỉ **đọc**, không thay đổi gì trong máy.

### 2. Xem

- **Đồ thị**: lăn chuột để phóng to, kéo để trượt, rê chuột để xem giá trị. Nét đứt là ngưỡng.
- **Bảng**: từng mẫu, giá trị vượt ngưỡng tô đỏ.
- **Thống kê**: thấp nhất, cao nhất, trung bình, MKT, số đợt và thời gian vượt ngưỡng.
- **Lọc dữ liệu**: chỉ xem và xuất một khoảng thời gian.

### 3. Xuất file

Bấm **Báo cáo PDF**, **Excel**, **CSV** hoặc **TXT** rồi chọn chỗ lưu. Đang lọc
thì file chỉ chứa phần đã lọc.

### 4. Lịch sử và so sánh

![Lịch sử và so sánh](docs/images/lich-su.png)

Trang **Lịch sử** giữ mọi lần tải, xem được cả khi không cắm máy. Bấm **Mở** để
xem lại, gõ vào ô ghi chú để đánh dấu, hoặc tích 2–6 dòng rồi bấm **So sánh**.

### 5. Cài đặt máy

![Trang cài đặt](docs/images/cai-dat.png)

1. Tải và xuất dữ liệu cần giữ trước.
2. Nếu máy đang ghi, bấm **Dừng ghi**.
3. Vào **Cài đặt**, sửa các mục cần đổi, bấm **Lưu cài đặt vào máy**.

> [!CAUTION]
> **Lưu cài đặt vào máy** và **Đặt lại nhanh** (đồng bộ giờ) đều **xoá toàn bộ
> dữ liệu trong máy đo**. App tự sao lưu lên máy tính trước, nhưng không nạp
> ngược vào máy đo được.

Muốn **lấy dữ liệu rồi xoá máy** trong một lần: bấm **Xuất Excel và xoá**. App
dừng ghi (nếu đang ghi), tải dữ liệu, lưu file Excel vào `Tài liệu/GSP-6 Pro/`
và vào **Lịch sử**, rồi mới xoá. Lưu file lỗi thì không xoá gì.

**Xuất Excel và xoá**, **Đặt lại nhanh** và `gsp6 sync-time` đều chuyển máy sang
kiểu khởi động **Ghi ngay** để máy ghi tiếp mà không cần bấm nút. Muốn kiểu khác
thì chọn lại trong **Cài đặt**.

Máy đã dừng hoặc còn trống: bấm **Bắt đầu ghi**. Máy không có lệnh bắt đầu ghi
riêng, nên app đặt lại máy sang **Ghi ngay**; nếu máy còn mẫu, app lưu file Excel
trước rồi mới xoá. Xem màn hình máy để chắc là máy đang ghi, cả sau khi rút cáp.

Cài nhiều máy giống nhau: bấm **Lưu mẫu…** ở máy đầu, rồi **Nạp mẫu…** ở máy
sau và bấm **Lưu cài đặt vào máy**.

## Lần đầu cắm máy thật

Vì app chưa được thử với máy thật, hãy kiểm tra trước khi đổi cài đặt:

1. `gsp6 doctor` – máy tính có thấy thiết bị không.
2. `gsp6 info` – số serial, giờ, chu kỳ ghi, ngưỡng có khớp với máy không.
3. `gsp6 backup` – lưu cấu hình và dữ liệu thô. Đối chiếu vài mẫu trong file CSV với máy.

Cả ba đúng mới dùng phần **Cài đặt**. Nên có sẵn một máy Windows/macOS có
ElitechLog để cài lại nếu có gì sai.

Gặp lỗi thì mở issue, kèm nguyên văn thông báo. File sao lưu trong
`~/.local/share/gsp6pro/backups/` giúp dò lỗi, nhưng nó chứa số serial và dữ
liệu đo của bạn.

## Dòng lệnh

```sh
gsp6 info                         # thông tin và cài đặt
gsp6 download -o bao-cao.pdf      # tải dữ liệu (.csv .txt .xlsx .pdf)
gsp6 history                      # các lần tải đã lưu
gsp6 export 3 du-lieu.xlsx        # xuất lần tải số 3
gsp6 configure --interval 600 --temp-high 8 --temp-low 2
gsp6 configure --help             # mọi tuỳ chọn cài đặt
gsp6 template mau.json            # lưu cài đặt làm mẫu
gsp6 configure --template mau.json
gsp6 sync-time                    # đồng bộ giờ rồi ghi ngay (xoá dữ liệu)
gsp6 stop                         # dừng ghi
gsp6 web                          # giao diện trên trình duyệt, tốn ít RAM hơn
```

## Chạy trong WSL2

WSL không tự thấy USB. Cần chuyển thiết bị từ Windows sang:

```powershell
# PowerShell (Admin), một lần
winget install usbipd
usbipd list                      # tìm BUSID của máy (VID 04d8, 0416 hoặc 246c)
usbipd bind --busid <BUSID>
# mỗi lần cắm lại
usbipd attach --wsl --busid <BUSID>
```

```sh
# trong WSL, sau mỗi lần khởi động lại WSL
sudo modprobe vhci-hcd usbhid hid-generic
```

## Giới hạn

- Không có: nâng cấp firmware, chữ ký điện tử 21 CFR Part 11, đặt mật khẩu.
- Ngưỡng nhiều mức, thời gian trễ báo động, mã chuyến: phần mềm gốc cũng không
  cho chỉnh trên GSP-6 Pro (mã chuyến chỉ hiển thị).
- Máy chỉ lưu giờ bắt đầu ghi. Giờ của từng mẫu được tính từ chu kỳ ghi. Nếu bật
  "ghi mỗi phút khi vượt ngưỡng" thì hãy kiểm tra giờ mẫu cuối so với thực tế.
- GSP-6 Pro WHO chỉ đọc được. GSP-6 đời cũ (cổng COM) không hỗ trợ.

## Phát triển

```sh
./gsp6 --demo                          # chạy thẳng từ thư mục mã nguồn
python3 -m unittest discover -s tests
```

Xuất PDF cần `python3-reportlab` và `fonts-dejavu-core` (file `.deb` tự cài).

Elitech, ElitechLog và GSP-6 là tên của chủ sở hữu tương ứng; dự án này không
liên kết với họ.

## Giấy phép

[MIT](LICENSE).

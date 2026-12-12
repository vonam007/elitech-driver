# GSP-6 Pro cho Linux

App không chính thức để đọc và cài đặt data logger Elitech GSP-6 Pro.

> **Chưa thử với máy thật.** Giao thức được lấy từ code của ElitechLog 8.0.6.4
> (xem [docs/protocol.md](docs/protocol.md)) và mới chỉ chạy với máy giả lập.

## Cài đặt (Ubuntu, Debian, Mint)

```sh
packaging/build-deb.sh
sudo apt install ./dist/gsp6pro_0.3.0_all.deb
```

Sau đó mở **GSP-6 Pro** trong menu ứng dụng, hoặc gõ `gsp6`.
Muốn xem thử khi chưa có máy: `gsp6 --demo`.

Không muốn cài: chạy `./gsp6` ngay trong thư mục này.

## Lần đầu cắm máy thật

Làm theo đúng thứ tự, ba bước đầu chỉ **đọc**, không đụng vào dữ liệu trong máy:

1. `gsp6 doctor` – máy tính có thấy thiết bị không.
2. `gsp6 info` – thông tin có khớp với màn hình máy không (số serial, giờ, chu kỳ ghi, ngưỡng).
3. `gsp6 backup` – lưu cấu hình và dữ liệu thô. Đối chiếu vài mẫu trong file CSV với máy.

Chỉ khi cả ba đều đúng mới dùng phần **Cài đặt**, vì mọi thay đổi cài đặt đều
xoá dữ liệu trong máy. Nên có sẵn một máy Windows/macOS có ElitechLog để cài lại
nếu có gì sai.

Lỗi thì gửi lại nguyên văn thông báo, kèm file `.json` trong
`~/.local/share/gsp6pro/backups/` nếu có.

## Nếu chạy trong WSL2

WSL không tự thấy USB. Cần chuyển thiết bị từ Windows sang:

```powershell
# PowerShell (Admin), một lần
winget install usbipd
usbipd list                      # tìm BUSID của máy (VID 04d8 hoặc 0416)
usbipd bind --busid <BUSID>
# mỗi lần cắm lại
usbipd attach --wsl --busid <BUSID>
```

```sh
# trong WSL, sau mỗi lần khởi động lại WSL
sudo modprobe vhci-hcd usbhid hid-generic
```

## Tính năng

- Đọc thông tin máy, tải dữ liệu, tự đọc khi cắm máy.
- Đồ thị (phóng to, kéo, trục X theo giờ hoặc số thứ tự), bảng, lọc theo thời gian.
- Thống kê: thấp nhất, cao nhất, trung bình, MKT, số đợt và thời gian vượt ngưỡng.
- Xuất báo cáo PDF, Excel, CSV, TXT.
- Lịch sử mọi lần tải (ghi chú, xoá, so sánh tối đa 6 lần trên một đồ thị).
- Cài đặt: tên, mô tả, chu kỳ, đơn vị °C/°F, loại đầu dò, ghi ngay / bấm nút /
  hẹn giờ, trễ khởi động, dừng bằng nút, ghi vòng, ngưỡng nhiệt và ẩm, ghi mỗi
  phút khi vượt, còi, tiếng phím, thời gian sáng màn hình, số ngày cao/thấp
  nhất, hiệu chỉnh đầu dò.
- Lưu và nạp mẫu cấu hình để cài nhiều máy giống nhau.

Lịch sử nằm ở `~/.local/share/gsp6pro/history.db`, bản sao lưu trước mỗi lần cài
đặt ở `~/.local/share/gsp6pro/backups/`.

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
gsp6 sync-time                    # đồng bộ giờ (xoá dữ liệu)
gsp6 stop                         # dừng ghi
gsp6 web                          # giao diện trên trình duyệt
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
python3 -m unittest discover -s tests
```

Xuất PDF cần `python3-reportlab` và `fonts-dejavu-core` (file `.deb` tự cài).

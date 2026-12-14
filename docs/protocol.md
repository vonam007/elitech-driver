# Giao thức USB HID của GSP-6 Pro

Lấy bằng cách dịch ngược `DL.exe` của ElitechLog 8.0.6.4 (bản Windows, tải từ
elitechlog.com) để tương thích trên Linux. Chưa kiểm chứng trên máy thật.
Dự án [python-elitech](https://github.com/pasccom/python-elitech) mô tả cùng họ
khung lệnh cho các model khác.

## Thiết bị

HID, VID `0x04D8`, `0x0416` hoặc `0x246C` (FMSH, PID `0x9001`), report 64 byte, không đánh số report.
Model đọc từ 2 byte đầu của khối 0: 53254 (GSP-6 Pro), 53259 (Ink), 53258 (WHO).

## Khung

```
33 CC 00 | tổng độ dài | lệnh | mở rộng | 00 | off[15:8] off[7:0] off[23:16] | số lượng | dữ liệu | tổng kiểm
```

Tổng kiểm là tổng các byte phía trước, lấy 8 bit thấp. Phản hồi lặp lại header,
dữ liệu bắt đầu ở byte 11.

| Lệnh | Ý nghĩa |
|------|---------|
| 0x01 | đọc bản ghi (offset và số lượng tính theo mẫu, tối đa 12) |
| 0x03 | đọc cấu hình |
| 0x04 | ghi cấu hình |
| 0x05 | đọc thống kê (giờ bắt đầu ghi ở địa chỉ 0, byte 8..14) |
| 0xC0 | byte mở rộng 0x02: xoá bộ nhớ, 0x03: dừng ghi |

Ghi cấu hình gồm 7 khung ở địa chỉ 0, 48, 96, 152, 204, 253, 316, sau đó gửi
lệnh xoá bộ nhớ. Vị trí từng trường: xem `gsp6pro/config.py`.

## Vài trường dễ hiểu nhầm

| Trường | Cách mã hoá |
|--------|-------------|
| trễ khởi động (main[16:18]) | đơn vị 10 giây, chỉ dùng khi khởi động bằng nút |
| giờ hẹn (main[0:7]) | 7 byte ngày giờ, chỉ khi khởi động kiểu 2 |
| còi (alarm[28]) | số tiếng 0, 3 hoặc 10 (không phải bật/tắt) |
| lặp còi (alarm[29]) | mã 1=5, 2=10, 4=20, 6=30 phút |
| ghi mỗi phút khi vượt (alarm[20]) | cờ 0/1, không phải số phút |
| màn hình sáng (info[38] bit 4..7) | 15=luôn, 1=15s, 2=30s, 3=45s, 4=60s |
| số ngày cao/thấp nhất (alarm[23] bit 3..6) | 0..15 |
| đơn vị (info[33] bit 3) | 1 = °F, ngưỡng và bản ghi theo đơn vị này |

Các khung ghi do `build_write_frames` tạo ra đã được so từng byte (trừ giờ hiện
tại và tổng kiểm) với hàm `GetListForSet` trích từ ElitechLog trên 4500 bộ cài
đặt ngẫu nhiên. Việc này chứng minh khớp với phần mềm gốc, không chứng minh máy
thật nhận đúng.

## Bản ghi (4 byte)

| Byte | Bit 7 | 6 | 5 | 4 | 3..0 |
|------|-------|---|---|---|------|
| 0 | đánh dấu | kênh 1 báo lỗi | dừng | kênh 1 âm | kênh 1, phần cao |
| 1 | kênh 1, phần thấp ||||| 
| 2 | ánh sáng | kênh 2 báo lỗi | tạm dừng/rung | kênh 2 âm | kênh 2, phần cao |
| 3 | kênh 2, phần thấp |||||

Giá trị chia 10. Kênh 2 bằng 400.0 nghĩa là không có.

## Chỗ cố ý làm khác ElitechLog

Khi tính giờ mẫu với chu kỳ rút ngắn, ElitechLog coi ngưỡng thấp thứ ba là 0
và gần như bỏ qua ngưỡng ẩm. Ở đây dùng đúng các ngưỡng đã cài.

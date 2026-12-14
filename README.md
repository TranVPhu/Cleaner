# Phu_Don_Rac

Công cụ dọn file rác cho Windows (kiểu CCleaner), viết bằng Python + Tkinter, không cần thư viện ngoài.

## Chạy

```
python main.py                         # giao diện
python main.py --list                  # liệt kê hạng mục
python main.py --scan                  # quét các hạng mục mặc định (không xoá)
python main.py --clean user_temp edge --yes
```

Một số mục (File tạm Windows, Windows Update...) cần quyền Administrator — bấm **Chạy với quyền Admin** trong giao diện.

## Tab "Tối ưu hệ thống"

Gồm cả phần Windows 11 bên dưới, trong cùng một trang cuộn.

- **hiberfil.sys**: rút gọn (giữ Fast Startup) / tắt hẳn / bật đầy đủ (`powercfg /h`).
- **pagefile.sys**: đặt cố định N GB hoặc để Windows tự quản lý (cần khởi động lại).
- **WSL**: thu gọn file `ext4.vhdx` (apt clean + fstrim + `diskpart compact vdisk`) hoặc chuyển distro sang ổ khác (`wsl --manage --move`).
- **Giới hạn RAM WSL** (Ubuntu + Docker): ghi `memory=` vào `%USERPROFILE%\.wslconfig`, áp dụng bằng `wsl --shutdown`.
- **Gập máy & chế độ ngủ**: chọn hành động khi gập máy, ngắt mạng khi ngủ, chặn chuột đánh thức, tạo báo cáo `powercfg /sleepstudy`. Nút nền xanh lá là chế độ đang bật.
- **WinSxS**: *Phân tích* (`DISM /AnalyzeComponentStore` — dung lượng thực, lần dọn gần nhất; kết quả lưu ở `%LOCALAPPDATA%\Phu_Don_Rac\winsxs.json`) và *Dọn* (`DISM /Online /Cleanup-Image /StartComponentCleanup`).

## Tab "Phân tích ổ đĩa"

Chọn ổ (mặc định D:) rồi *Quét ổ đĩa*. Quét chỉ đọc; chỉ xoá những mục bạn tick và xác nhận.

- **Tổng quan**: cây thư mục theo dung lượng, gợi ý chỗ nên dọn, *Nén ổ ảo Docker* (cần Admin, thoát Docker Desktop trước).
- **File lớn**: lọc theo dung lượng và loại; đưa vào Thùng rác, xoá vĩnh viễn hoặc chuyển sang ổ khác.
- **File trùng**: so nội dung; mặc định bỏ qua thư mục hệ thống, thư mục lập trình và dữ liệu Zalo; mỗi nhóm luôn giữ ít nhất một bản.
- **Zalo**: thống kê thư mục `media` theo nhóm và loại, lọc theo tuổi, xem thử trước khi xoá. Không đụng tới lịch sử chat (`message`). Ảnh / file đã xoá thì Zalo không mở lại được.
- **Thư mục dự án**: `node_modules`, venv, `build`, `.dart_tool`, `bin`/`obj`… chỉ liệt kê khi có file dự án bên cạnh chứng tỏ tạo lại được.

Các bảng: bấm tiêu đề cột để sắp tăng / giảm dần, kéo mép cột để đổi độ rộng.

Không cho xoá: thư mục hệ thống, pagefile / hiberfil, file `.vhdx`, lịch sử chat Zalo.

## Thanh tiến trình

Mọi tác vụ đều hiện % (`cleaner/progress.py`). Việc Windows không báo tiến độ (ngủ đông, gập máy,
điểm khôi phục, quét WSL…) hiện "khoảng N%", ước lượng theo thời gian của lần chạy trước.

## Tab "RAM & Khởi động"

- **RAM**: % RAM đang dùng (tự cập nhật). *Giải phóng RAM* thu gọn bộ nhớ của mọi tiến trình (`EmptyWorkingSet`, tạm thời); *Xoá bộ nhớ chờ* xoá standby list (cần Admin).
- **Ứng dụng đang chạy**: gộp theo tên, sắp theo RAM; chọn và *Đóng ứng dụng đã chọn* (buộc tắt cả tiến trình con). Tiến trình của Windows / bị bảo vệ không cho đóng.
- **Khởi động cùng Windows**: bật/tắt giống tab Startup apps của Task Manager (ghi `StartupApproved`, không xoá mục gốc). Mục "Mọi người dùng" cần Admin.

### Phần Windows 11 (trong tab "Tối ưu hệ thống")

Màu trạng thái: xanh lá = đã tối ưu / đã tắt / đã gỡ, cam = chưa, xám = không có trên máy.

- **Tinh chỉnh**: ứng dụng nền, Widgets, telemetry, hiệu ứng trong suốt, Bing trong Start, quảng cáo/gợi ý, Game Bar. Ghi registry trực tiếp; mỗi mục có giá trị khôi phục riêng và hiển thị trạng thái hiện tại (✔ đã áp dụng / chưa áp dụng). Nếu Windows chặn ghi chính sách tắt Widgets thì app gỡ gói *Windows Web Experience Pack*; *Khôi phục* sẽ mở Microsoft Store để cài lại.
- **Dịch vụ ít dùng**: tắt (Disabled) / khôi phục đúng kiểu khởi động mặc định của Windows (`sc.exe config`).
- **Gỡ ứng dụng cài sẵn**: chỉ gỡ ứng dụng có trên máy, kiểm tra lại sau khi gỡ; ứng dụng không có trên máy bị làm mờ.
- **Tạo điểm khôi phục** (bỏ giới hạn 1 điểm/24 giờ và kiểm tra điểm mới có thật) và **Khởi động lại Explorer** (một số tinh chỉnh cần).
- Lưu ý: bản Windows Home không tắt hẳn được telemetry (mức tối thiểu), tinh chỉnh "ứng dụng nền" có thể làm mất thông báo của app Store.

## Tab "WSL & Docker"

- **Phân tích**: liệt kê rác bên trong distro WSL kèm dung lượng: Docker image không container nào dùng, Docker build cache, cache npm / pip / uv của từng người dùng, cache apt, systemd journal. Image đang được container dùng hiện màu xám, không chọn được.
- Nhấp vào dòng để tick / bỏ tick, rồi **Xoá mục đã chọn** (image xoá theo tên, không `-f`; journal giữ lại 50 MB gần nhất).
- **Thu gọn ổ ảo** (cần Admin): file `ext4.vhdx` không tự co lại, phải thu gọn thì ổ C: mới trống thêm. WSL sẽ bị tắt (dừng mọi container).

## Đóng gói thành .exe

```
pip install --upgrade pyinstaller altgraph
build.bat
```

Kết quả: `dist\Phu_Don_Rac.exe` (một file duy nhất, chạy trên máy không cài Python).

## Thêm hạng mục mới

Thêm một `Category(...)` vào `cleaner/categories.py`. Đường dẫn hỗ trợ biến môi trường (`%LOCALAPPDATA%`) và ký tự đại diện (`*`).

## An toàn

- Không đi theo / xoá symlink, junction.
- Không bao giờ xoá thư mục gốc của hạng mục; từ chối các thư mục hệ thống (`C:\`, `Windows`, hồ sơ người dùng...).
- File tạm chỉ xoá nếu cũ hơn 24 giờ; file đang được sử dụng sẽ bị bỏ qua.
- Chỉ xoá cache trình duyệt — không đụng tới cookie, lịch sử, mật khẩu.
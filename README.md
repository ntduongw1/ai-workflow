# Personal AI Workflow Vault

Kho lưu trữ riêng toàn bộ cấu hình, memory, plugin cục bộ và skill ngoài bộ Aki đang dùng trên máy Windows.

## Kiến trúc 2 repo

1. **`ntduongw1/akidevrule` (Private):** Bản sao thuộc quyền sở hữu của bạn cho bộ rule nguồn (`C:\Users\ADMIN\.aki\akidevrule-src` và bản dự phòng `D:\ai-vault\akidevrule`). Remote `upstream` trỏ tới `lacvietanh/akidevrule.git` nhưng đã khóa push (`DISABLED`).
2. **`ntduongw1/ai-workflow` (Private — repo này):** Lưu `GEMINI.local.md`, `CLAUDE.local.md`, `MEMORY.md`, `mcp_config.template.json` (đã lọc secret), 3 plugin cục bộ (`context-watchdog`, `execution-protocol`, `tinkercad-circuits-local`), các skill ngoài bộ Aki và script `backup.ps1` / `restore.ps1`.

---

## 1. Backup sau khi chỉnh sửa workflow

Chạy script để gom bản mới nhất từ ổ `C:\` vào `D:\ai-vault\ai-workflow`, lọc secret và xem diff:

```powershell
powershell -ExecutionPolicy Bypass -File D:\ai-vault\ai-workflow\backup.ps1
```

Sau khi kiểm tra `git status` / `git diff`, tự commit và push:

```powershell
git -C D:\ai-vault\ai-workflow add config plugins skills akidevrule-pin.json
git -C D:\ai-vault\ai-workflow commit -m "backup: update workflow"
git -C D:\ai-vault\ai-workflow push
```

---

## 2. Kiểm tra & kéo update từ upstream `akidevrule` (chủ động)

Không update mù. Luôn xem trước thay đổi từ `lacvietanh/akidevrule` trước khi merge:

```powershell
git -C C:\Users\ADMIN\.aki\akidevrule-src fetch upstream
git -C C:\Users\ADMIN\.aki\akidevrule-src log HEAD..upstream/master --oneline
git -C C:\Users\ADMIN\.aki\akidevrule-src diff HEAD..upstream/master
```

Nếu thấy an toàn và muốn nhận bản mới:

```powershell
git -C C:\Users\ADMIN\.aki\akidevrule-src merge upstream/master
git -C C:\Users\ADMIN\.aki\akidevrule-src push origin master
node C:\Users\ADMIN\.aki\akidevrule-src\install.mjs
```

Sau đó rà lại `C:\Users\ADMIN\.gemini\GEMINI.local.md` xem các bản vá local có còn khớp với rule mới không, rồi chạy lại `backup.ps1`.

---

## 3. Khôi phục trên máy mới

1. Clone repo này về máy mới (ví dụ `D:\ai-vault\ai-workflow`).
2. Chạy thử chế độ xem trước (`-DryRun`) để kiểm tra toàn bộ đường dẫn đích:

```powershell
powershell -ExecutionPolicy Bypass -File D:\ai-vault\ai-workflow\restore.ps1 -DryRun
```

3. Chạy khôi phục thật:

```powershell
powershell -ExecutionPolicy Bypass -File D:\ai-vault\ai-workflow\restore.ps1
```

4. Cài lại các marketplace plugin nếu cần bằng cách tham chiếu `config\gemini\marketplace-plugins.txt`, và kiểm tra lại `mcp_config.json` (điền các biến `<REDACTED_*>` nếu có và chỉnh lại đường dẫn tuyệt đối theo máy mới).

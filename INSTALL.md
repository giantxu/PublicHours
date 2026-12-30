# 安装与登录

## 安装

下载完整仓库并解压到有写入权限的目录，或运行 `git clone https://github.com/giantxu/PublicHours.git`。安装脚本会在项目下建立独立的 .venv 并安装 Chromium。

- macOS 使用 Python 3.11–3.13。在项目目录执行 `sh install.sh`，然后执行 `./run.sh`。如下载的 ZIP 未保留可执行权限，在项目目录运行 `chmod +x *.command *.sh`。
- Windows 安装 Python 3.11–3.13，确保 py 或 python 可用。双击 install.bat，随后双击 run.bat。中文路径可用双引号包裹。
- check 和 verify 同名启动器分别执行预检和历史核对。未指定工作簿时读取 PublicEntries 文件夹。

## 登录配置

第一次在可见浏览器中运行 `./run.sh --login` 或 `.\run.bat --login`。按需扫码，然后在浏览器填写用户名和密码。若已有 IMSEntry 设备信任或会话，首次启动可读取用户目录的 .imsentry/state.json，不会写回。已有本工具状态时优先使用它。需要重新认证时可用 `--fresh-login`。

工具使用独立的 Playwright 浏览器上下文，不要求在 Chrome 扩展中打开本地文件权限。登录成功后，本机用户主目录下的 .publichours/state.json 保存会话。切换律师账号时应使用 `--fresh-login` 并核对当前律师。

配置文件位置为 macOS 的 `~/.publichours/config.yaml` 或 Windows 的 `%USERPROFILE%\.publichours\config.yaml`。可复制 config.example.yaml 到该位置，按需指定 browser、lawyer、扫码等待时间。默认 chromium，可改为已安装的 chrome 或 msedge。无界面运行加 `--headless`，请先完成设备验证。

可运行 `--setup` 使用 macOS 钥匙串或 Windows 凭据管理器。也可以用 `--config` 明确指定已有 IMSEntry 的 config.yaml。与配置中的 username 配合使用时，密码按 PUBLICHOURS_PASSWORD 环境变量、已有配置中的 password、系统凭据库的顺序读取。不要将配置、会话或报告提交到 Git。

## 安装为智能体 Skill

运行安装脚本后，将完整仓库目录作为技能目录 ims-public-hours，或在技能根目录下创建同名目录链接指向本项目。保留根目录的 SKILL.md 与启动器，重启或打开新会话后可请求智能体预检或核对。跨电脑使用时在目标机重新安装依赖，避免复制虚拟环境或会话。

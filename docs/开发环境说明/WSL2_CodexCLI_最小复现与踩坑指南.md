# WSL2 + Codex CLI 最小复现路径与踩坑指南

适用环境：

- Windows 11
- WSL2
- Ubuntu 22.04
- Windows 端继续使用 ChatGPT / Codex App
- WSL2 中单独使用 Codex CLI
- 本机代理端口：`127.0.0.1:7897`（你们看一下自己的梯子是不是这个代理端口）

---

# 一、最小复现路径

## 1. 在 WSL2 创建项目目录

进入 WSL 后：

```bash
cd ~
mkdir -p ~/fodex
cd ~/fodex
pwd
```

正常应看到：

```text
/home/yl/fodex
```

以后 AMD / fodex 项目就只放这里。

不要把主仓库放到：

```text
/mnt/c/...
/mnt/d/...
```

---

## 2. Windows App 不要切到 WSL

Windows 的 ChatGPT / Codex App：

```text
保持 Windows native
```

不要为了这个项目把 App 的 Agent environment 切到 WSL。

WSL 项目直接使用 Linux 版 Codex CLI。

---

## 3. 如果代理下 TLS 1.3 报错，先验证 TLS 1.2

测试：

```bash
curl -Iv --tls-max 1.2 \
  --proxy http://127.0.0.1:7897 \
  https://auth.openai.com
```

如果看到类似：

```text
SSL connection using TLSv1.2
SSL certificate verify ok.
HTTP/2 403
```

说明链路已经通了。

这里的 `403` 是 Cloudflare challenge，不代表 TLS 失败。

---

## 4. 为安装器准备临时 TLS 1.2 配置

```bash
mkdir -p ~/.curl-tls12
printf '%s\n' 'tls-max = 1.2' > ~/.curl-tls12/.curlrc
```

---

## 5. 安装 Codex CLI

```bash
CURL_HOME="$HOME/.curl-tls12" \
curl -fsSL https://chatgpt.com/codex/install.sh \
| CURL_HOME="$HOME/.curl-tls12" sh
```

安装成功后：

```bash
source ~/.bashrc
codex --version
```

---

## 6. 启动 Codex

```bash
cd ~/fodex
codex
```

然后按提示登录 ChatGPT。

到这里，WSL2 下的 Codex CLI 就可以用了。

---

# 二、踩坑指南

## 1. `codex: command not found`

### 原因

WSL 里没有安装 Linux 版 Codex CLI。

Windows App 自己虽然带有 Windows 版 `codex.exe`，但和 WSL 不是一回事。

### 处理

按上面的官方安装流程单独安装 Linux CLI。

不要直接执行 Ubuntu 自动提示的：

```bash
sudo snap install codex
```

---

## 2. 安装成功后还是 `codex: command not found`

### 原因

安装器已经把 PATH 写进 `.bashrc`，但当前终端还没有重新加载。

### 处理

```bash
source ~/.bashrc
codex --version
```

或者临时：

```bash
export PATH="$HOME/.local/bin:$PATH"
```

---

## 3. `SSL routines::unexpected eof while reading`

### 本次实际原因

WSL 通过本机代理：

```text
127.0.0.1:7897
```

建立 HTTP CONNECT 没问题，但 TLS 1.3 握手被中断。

普通测试：

```bash
curl -Iv --proxy http://127.0.0.1:7897 https://auth.openai.com
```

表现为：

```text
HTTP/1.1 200 Connection established
...
SSL routines::unexpected eof while reading
```

### 处理

强制 TLS 1.2：

```bash
curl -Iv --tls-max 1.2 \
  --proxy http://127.0.0.1:7897 \
  https://auth.openai.com
```

如果这样成功，就说明问题在 TLS 1.3 链路。

---

## 4. 为什么这样仍然会失败

```bash
curl --tls-max 1.2 -fsSL https://chatgpt.com/codex/install.sh | sh
```

### 原因

外层 curl 只负责下载 `install.sh`。

安装脚本内部还会再次调用 curl 去访问：

```text
releases.openai.com
GitHub Releases
```

这些内部 curl 不会自动继承外层的：

```text
--tls-max 1.2
```

### 正确做法

用临时 `.curlrc`：

```bash
mkdir -p ~/.curl-tls12
printf '%s\n' 'tls-max = 1.2' > ~/.curl-tls12/.curlrc
```

然后：

```bash
CURL_HOME="$HOME/.curl-tls12" \
curl -fsSL https://chatgpt.com/codex/install.sh \
| CURL_HOME="$HOME/.curl-tls12" sh
```

这样安装脚本内部启动的 curl 也会强制 TLS 1.2。

---

## 5. Windows App 切到 WSL 后一直转圈 / 登不上

本次实际踩过这个坑。

如果之前把 Windows Codex App 切成 WSL 模式，可能出现 App 登录/工作区一直转圈。

### 恢复方法

PowerShell：

```powershell
notepad "$env:USERPROFILE\.codex\config.toml"
```

找到：

```toml
[desktop]
runCodexInWindowsSubsystemForLinux = true
```

改为：

```toml
[desktop]
runCodexInWindowsSubsystemForLinux = false
```

如果还有：

```toml
[desktop.open-in-target-preferences]
global = "wsl"
```

删除：

```toml
global = "wsl"
```

保存后：

```powershell
wsl --shutdown
```

再重新打开 Windows App。

### 最终原则

以后：

```text
Windows App → Windows native
WSL2        → Codex CLI
```

两边分开，不再互相切环境。

---

# 三、以后直接照这个流程

```text
1. WSL 中进入 ~/fodex
2. Windows App 保持 Windows native
3. WSL 单独安装 Linux Codex CLI
4. 如果 HTTPS EOF，测试 TLS 1.2
5. 用 CURL_HOME + .curlrc 强制安装脚本内部 curl 走 TLS 1.2
6. source ~/.bashrc
7. codex
8. 登录成功后只在 WSL CLI 里开发这个项目
```

这就是这次实际跑通的最短路径。

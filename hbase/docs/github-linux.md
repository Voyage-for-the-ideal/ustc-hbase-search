# 从私有 GitHub 仓库直接部署到 Linux

以下步骤使用仓库专用的**只读部署密钥**。本机登录 Linux 的 SSH 密钥和 Linux 用来访问 GitHub 的 SSH 密钥是两回事。不要上传私钥，也不要复用 SoulNPC 的密钥。

## 1. 在服务器生成专用密钥

从本机 PowerShell 运行 `ssh server` 登录已有服务器。以下命令在 **Linux 服务器**执行：

```bash
sudo apt-get update
sudo apt-get install -y git openssh-client
install -d -m 700 "$HOME/.ssh"
ssh-keygen -t ed25519 -C "ustc-hbase-search read-only deploy" -f "$HOME/.ssh/ustc_hbase_github"
cat "$HOME/.ssh/ustc_hbase_github.pub"
```

首次生成即可；已有专用密钥就复用它。复制输出的 **.pub 公钥**一行。

## 2. 把公钥授权给这个仓库

在 GitHub 打开 [仓库 Deploy keys](https://github.com/Voyage-for-the-ideal/ustc-hbase-search/settings/keys)，点 **Add deploy key**。标题可填 `Linux HBase experiment`，粘贴公钥，**不勾选 Allow write access**。[GitHub 部署密钥文档](https://docs.github.com/en/authentication/connecting-to-github-with-ssh/managing-deploy-keys)

## 3. 直接拉取代码

在 Linux 终端运行。首次连接 GitHub 时，对照 [GitHub 官方 SSH 主机指纹](https://docs.github.com/en/authentication/keeping-your-account-and-data-secure/githubs-ssh-key-fingerprints)核对显示的指纹后再接受。

```bash
ssh_command="ssh -i $HOME/.ssh/ustc_hbase_github -o IdentitiesOnly=yes"
git -c core.sshCommand="$ssh_command" clone \
  git@github.com:Voyage-for-the-ideal/ustc-hbase-search.git \
  "$HOME/ustc-hbase-search"
git -C "$HOME/ustc-hbase-search" config --local core.sshCommand "$ssh_command"
```

后续更新只需运行：

```bash
git -C "$HOME/ustc-hbase-search" pull --ff-only origin main
```

如果目录里已经有 Git 克隆，保留现有目录并检查 `git remote -v`；把它的 `origin` 改成上述 SSH 地址，设置该仓库的 `core.sshCommand`，再拉取更新。若仅从压缩包解开，没有 `.git`，将代码克隆到一个新目录。不要覆盖已有运行数据。

如果连接 GitHub 的 22 端口超时，可把克隆命令里的仓库地址换成：

```text
ssh://git@ssh.github.com:443/Voyage-for-the-ideal/ustc-hbase-search.git
```

仍使用同一只读密钥，并核对主机指纹。若提示 `Permission denied (publickey)`，检查仓库设置中是否添加了服务器生成的那一行公钥，以及当前命令是否指向对应的私钥文件。[GitHub：通过 443 端口使用 SSH](https://docs.github.com/en/authentication/troubleshooting-ssh/using-ssh-over-the-https-port)

## 4. 启动实验

进入 `$HOME/ustc-hbase-search/hbase`，按 [README](../README.md)安装依赖和集群。Ubuntu 依赖里包括 `antiword`，用于旧版 Word 正文。

GitHub 仓库只有代码、配置和统计。**拉取代码不会迁移语料或 HBase 数据**：服务器需要重新采集建表，或使用你通过 SSH 单独上传的验收语料。若复用此前的服务进程，拉取后重启网页，切换到新快照的表前缀。

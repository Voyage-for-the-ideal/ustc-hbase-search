# 从 GitHub 部署到 Linux

仓库已公开。通过 HTTPS 拉取代码时无需配置 GitHub 部署密钥。

## 首次拉取

通过 SSH 登录服务器后执行：

```bash
git clone https://github.com/Voyage-for-the-ideal/ustc-hbase-search.git \
  "$HOME/ustc-hbase-search"
cd "$HOME/ustc-hbase-search/hbase"
```

按 [README](../README.md) 安装依赖、准备索引并启动网页。若已有 HBase 快照，沿用对应的 `USTC_TABLE_PREFIX`。

## 更新已有克隆

先用 `git status --short` 检查有无本地修改，确认 `origin` 指向本仓库，再拉取：

```bash
git -C "$HOME/ustc-hbase-search" pull --ff-only origin main
```

如果已有目录来自部署归档而非 Git 克隆，克隆到新目录，保留旧部署和数据。GitHub 只保存代码、配置和统计，拉取代码不会迁移语料或 HBase 数据。更新代码后重启网页进程，继续使用原快照。

# AI 电商智能体 · 仓山 1.94 部署包

[下载部署包 ZIP](https://github.com/lisajen199287-dot/ai-ecommerce-agent-dokploy/releases/latest/download/ai-ecommerce-agent-dokploy.zip) · [查看最新发布](https://github.com/lisajen199287-dot/ai-ecommerce-agent-dokploy/releases/latest) · [查看上线说明](./DEPLOY.txt)

在发布页的 **Assets** 下下载 **ai-ecommerce-agent-dokploy.zip**，约 469 MiB。将这个 ZIP 原样上传到 Dokploy 的 Drop。GitHub 自动生成的 Source code 压缩包只包含说明文件，无法用于部署。

## 切换现有服务

1. 备份当前镜像、运行时配置和 `/data` 持久卷。保留现有业务环境变量，合并项目负责人通过私密渠道提供的 `.env.sso`。不要把密钥上传到 GitHub。
2. 依照 [上线说明](./DEPLOY.txt) 更新原应用，确认代理和端口。单副本运行，避免两个实例同时写同一数据卷。
3. 从登录入口验证回跳、个人工作台和退出。确认成功后再更新评审入口。切换后原共享密码停用，原演示数据仍保留在原卷，用户的个人空间独立。

## 校验下载

从同一个发布版本下载 ZIP、DEPLOY.txt 和 SHA256SUMS，放在同一目录。Linux 下运行 `sha256sum -c SHA256SUMS`，macOS 下运行 `shasum -a 256 -c SHA256SUMS`。

此仓库用于交付部署文件，实际运行的源码、前端构建产物和 Linux 依赖位于发布附件中。公开版不含默认共享密码或实例密钥，私密运行时配置由项目负责人另行提供。

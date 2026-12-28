# AI 电商智能体 · 仓山 1.94

从 GitHub 的 `main` 分支直接构建。根目录的 [Dockerfile](./Dockerfile) 会编译前端、安装 Python 依赖，并下载和校验模型及字体。首次构建需要联网。

## 单点登录

电商首页会自动发起仓山授权。通过门户首次免密进入还需要仓山识别当前客户的登录状态。认证端可使用[仓山授权页接入模块及说明](./deployment/cangshan/README.md)。若已有兼容的免密入口，设置电商运行时变量 `AIEC_SSO_AUTHORIZE_URL` 即可使用该入口。

## 在 Dokploy 部署

| 设置 | 值 |
| --- | --- |
| 来源 | Git |
| 仓库地址 | `https://github.com/lisajen199287-dot/ai-ecommerce-agent-dokploy.git` |
| 分支 | `main` |
| 构建路径 | `/` |
| 构建类型和文件名 | `Dockerfile` |
| 构建上下文 | `.` |
| 容器端口 | `8080` |
| 持久卷挂载点 | `/data` |
| 健康检查 | `/healthz` |

**部署前**，在应用运行时环境中合并项目负责人私下提供的 `.env.sso`，保留原有业务变量。仓库中的 [配置示例](./deployment/dokploy/sso.env.example) 留空了实例 ID 和服务密钥。请勿将真实值写入代码、构建参数或前端。

更新现有服务时，请先看 [切换与验收步骤](./DEPLOY.txt)。以后更新只需从同一分支重新构建部署。

## 命令行构建

```sh
git clone https://github.com/lisajen199287-dot/ai-ecommerce-agent-dokploy.git
cd ai-ecommerce-agent-dokploy
docker build -t aiec .
```

## 源码目录

- [前端和测试](./apps/design-workbench)
- [Python 后端和测试](./services/local_app)
- [容器入口和单点登录测试](./deployment/dokploy)

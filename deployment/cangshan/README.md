# 仓山授权页接入

这段代码由仓山认证站的前端加载，不能放进电商页面。它沿用当前联调版授权页调用的同源 `POST /identity/connect/api/platform/v1/oauth/authorize`。电商不处理门户密码，也不接收门户的 Cookie 或 CSRF 值。

## 登录页接入点

在现有 `/identity/connect/login` 页面恢复客户会话之后、展示登录表单之前，导入同目录的 [resume-customer.mjs](./resume-customer.mjs)。由认证站从自己的会话和已登记应用中取得以下数据。

- `registration` 是当前电商应用的可信登记记录，包含 `projectId`、`appInstanceId`、`redirectUri`。不得从地址栏复制这三项作为登记记录。
- `session` 是当前有效的客户会话。使用平台确认的 `realm`、`projectId`、`csrf`。在认证站确认该客户已获准访问此应用、当前身份已选定且无需再次确认时，才将 `canAuthorizeWithoutPrompt` 设为真。这个字段是接入模块的参数，由平台授权逻辑计算，不能把它写死或取自浏览器查询参数。
- 没有有效客户会话时传 `null`。只有本地演示身份、没有仓山客户会话的门户，须先接入仓山客户登录。运营管理账号不能替代客户会话。

以下函数供现有授权页调用。参数由认证站提供，沿用平台现有的交互登录及错误提示。

```js
import { enterFromPortal } from './resume-customer.mjs';

export async function startLogin({ registration, session, showLogin, showError }) {
  try {
    if (await enterFromPortal({ registration, session })) return;
    showLogin();
  } catch {
    showError('授权暂不可用，请稍后重试。');
  }
}
```

成功时页面直接跳到电商已登记的回调。没有会话、需要选身份或需要确认时，保留原有交互。授权服务仍须核实客户会话、CSRF、应用权限、回调和 PKCE。禁止将用户信息、会话凭据、授权码或完整回调查询串写入日志。

## 地址与上线

- 复用原认证页时，电商环境变量保持原值。若平台已有兼容仓山 V2 的独立免密授权页，可在电商运行时设置 `AIEC_SSO_AUTHORIZE_URL` 为该 HTTPS 页的完整地址。该页面接收 `app`、`project_id`、`redirect_uri`、`state`、`challenge`，不要在配置中附加查询参数。后端 API 仍使用 `AIEC_SSO_BASE_URL`。如认证站本身的同源 API 前缀不同，可向 `enterFromPortal` 传入以斜线结尾的 `apiBase`。
- 门户菜单使用 [门户进入电商](https://portalgray.cii-group.com/dokpoly/aiec/auth/cangshan/portal)，在顶层窗口打开。该入口在切换账号时重新向仓山请求当前身份。日常收藏使用 [电商首页](https://portalgray.cii-group.com/dokpoly/aiec/)。
- 回调沿用 `https://portalgray.cii-group.com/dokpoly/aiec/auth/cangshan/callback`。改动无需重新注册实例。前端不得包含实例密钥。
- 此目录不随电商 Docker 镜像部署到仓山。只部署电商镜像时，现有认证页仍按其原有逻辑决定是否要求密码。

## 验证

本目录运行 `node --test resume-customer.test.mjs`。真实验收必须使用全新的浏览器会话，只登录统一门户，再点电商，核实无需重新输入密码且工作台账号正确。切换门户用户再进入时必须显示新用户。注销电商后刷新，原会话必须失效。

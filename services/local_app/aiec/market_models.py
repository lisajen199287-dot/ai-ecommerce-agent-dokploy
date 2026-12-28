"""Daily category forecasts. All three models use the same dated demand and calendar."""

from datetime import date, timedelta
import threading
import warnings
from .store import Failure

FIT = threading.Lock()


def recurrent(np, features, values, horizon):
    """Single-layer LSTM trained by backpropagation through 7 daily steps."""
    rng = np.random.default_rng(132)
    scale = max(1.0, float(values.std()))
    center = values.mean()
    y = (values - center) / scale
    past = np.column_stack((y, features[: len(y)]))
    x = np.stack([past[i : i + 7] for i in range(len(y) - 7)])
    target = y[7:, None]
    hidden = 10
    width = hidden + x.shape[2] + 1
    w = rng.normal(0, 0.19, (width, 4 * hidden))
    w[-1] = 0
    w[-1, hidden : 2 * hidden] = 1
    out = rng.normal(0, 0.15, (hidden + 1, 1))

    def forward(batch):
        h = c = np.zeros((len(batch), hidden))
        tape = []
        for xt in batch.transpose(1, 0, 2):
            z = np.column_stack((xt, h, np.ones(len(h))))
            gates = z @ w
            i, f, o = np.split(1 / (1 + np.exp(-np.clip(gates[:, : 3 * hidden], -40, 40))), 3, axis=1)
            g = np.tanh(gates[:, 3 * hidden :])
            prev, c = c, f * c + i * g
            t = np.tanh(c)
            h = o * t
            tape.append((z, prev, t, i, f, o, g))
        return np.column_stack((h, np.ones(len(h)))), tape

    for _ in range(110):
        h, tape = forward(x)
        error = (h @ out - target) / len(x)
        dh, dc, dw = error @ out[:-1].T, 0, np.zeros_like(w)
        for z, prev, t, i, f, o, g in reversed(tape):
            dc = dc + dh * o * (1 - t * t)
            da = np.column_stack(
                (dc * g * i * (1 - i), dc * prev * f * (1 - f), dh * t * o * (1 - o), dc * i * (1 - g * g))
            )
            dw += z.T @ da
            dh = (da @ w.T)[:, -hidden - 1 : -1]
            dc = dc * f
        w -= 0.13 * np.clip(dw, -1, 1)
        out -= 0.13 * np.clip(h.T @ error, -1, 1)
    result = []
    for step in range(horizon):
        h, _ = forward(past[-7:][None])
        v = float((h @ out)[0, 0])
        result.append(center + scale * v)
        past = np.vstack((past, np.r_[v, features[len(y) + step]]))
    return result


def forecast(data, category, horizon, events):
    points = sorted((date.fromisoformat(day), float(qty)) for day, cat, qty in data if cat == category)
    if not 28 <= len(points) <= 730:
        raise Failure(422, "请选择有 28 至 730 天日销量的品类，每天一行。")
    if any(b[0] - a[0] != timedelta(days=1) for a, b in zip(points, points[1:])):
        raise Failure(422, "该品类存在日期重复或断档。请逐日填写，无销量的日期填 0。")
    if not FIT.acquire(blocking=False):
        raise Failure(409, "上一份预测正在计算，请稍后再试。")
    try:
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            import numpy as np
            import pandas as pd
            from prophet import Prophet
            from statsmodels.tsa.arima.model import ARIMA

            days = pd.date_range(points[0][0].isoformat(), periods=len(points) + horizon)
            active = [e for e in events if e["enabled"]]

            def hit(day, e):
                if e["repeat"]:
                    return day.strftime("%m-%d") == e["day"][5:]
                return day.date().isoformat() == e["day"]

            marks = [[e["name"] for e in active if hit(day, e)] for day in days]
            special = np.array([float(bool(x)) for x in marks])
            # Only observed event exposure provides evidence for estimating a lift.
            n = len(points)
            use = np.ptp(special[:n]) > 0
            week = np.eye(7)[days.dayofweek]
            exog = np.column_stack((week[:, 1:], special)) if use else week[:, 1:]
            y = np.array([v for _, v in points])
            log = np.log1p(y)
            ar = ARIMA(log, order=(1, 1, 1), exog=exog[:n]).fit(method_kwargs={"maxiter": 60})
            a = ar.forecast(steps=horizon, exog=exog[n:])
            model = Prophet(
                weekly_seasonality=True,
                daily_seasonality=False,
                yearly_seasonality=False,
                uncertainty_samples=0,
            )
            frame = pd.DataFrame({"ds": days})
            if use:
                model.add_regressor("event_day", standardize=False)
                frame["event_day"] = special
            model.fit(frame.iloc[:n].assign(y=log), seed=132)
            b = model.predict(frame.iloc[n:])["yhat"].values
            c = recurrent(np, exog, log, horizon)
            values = np.expm1(np.column_stack((a, b, c)))
            if not np.isfinite(values).all() or np.max(values) > 1e12:
                raise Failure(422, "销量波动过大，请检查异常值后重新预测。")
            values = np.maximum(values, 0)
            combined = np.rint(values.mean(axis=1)).astype(int).tolist()
            rows = [
                [day.date().isoformat(), total, *[round(x) for x in row], "、".join(names) or "—"]
                for day, total, row, names in zip(days[n:], combined, values, marks[n:])
            ]
            ratio = round((sum(combined[:7]) / sum(y[-7:]) - 1) * 100, 1) if sum(y[-7:]) else None
            note = "已按历史事件调整。" if use else "历史期缺少可对比的事件样本，仅标注日历，未假设销量提升。"
            return dict(
                title=category + "销量趋势",
                summary=f"未来 {horizon} 天预计售出 {sum(combined):,} 件，前 7 天 {sum(combined[:7]):,} 件。三种模型等权平均。"
                + note,
                headers=["日期", "综合预测", "ARIMA", "Prophet", "LSTM", "事件"],
                rows=rows,
                chart=dict(type="line", labels=[r[0][5:] for r in rows], values=combined, unit="件"),
                growth=ratio,
                category=category,
            )
    except ImportError as exc:
        raise Failure(503, "服务器缺少预测依赖，请核对部署包。") from exc
    except (ValueError, RuntimeError, ArithmeticError, OSError) as exc:
        raise Failure(422, "未能完成三模型预测，请检查销量和日期后重试。") from exc
    finally:
        FIT.release()

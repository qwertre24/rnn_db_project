"""模型定义：基于重构误差的序列自编码器（LSTM-AE / GRU-AE）。

为什么用自编码器做异常检测：
    只用正常数据训练，网络学会"正常序列长什么样"；遇到没见过的形态，
    重构误差变大 —— 无需故障样本即可训练，这是工业监控最常见的前提。

结构（编码-瓶颈-解码）：
    输入 (B, L, F)
      → RNN(F→H) 取最后时刻隐状态 h
      → Linear(H→Z) 得到瓶颈表示 z
      → 将 z 复制 L 次作为解码输入
      → RNN(Z→H) → Linear(H→F) 重构 (B, L, F)
    训练目标 = 重构 MSE；异常分 = 每个样本的重构 MSE。
"""
from __future__ import annotations

import torch
from torch import nn


class SeqAutoEncoder(nn.Module):
    def __init__(self, n_feat: int, hidden_dim: int = 32, latent_dim: int = 16,
                 num_layers: int = 1, rnn_type: str = "lstm"):
        super().__init__()
        rnn_cls = nn.LSTM if rnn_type.lower() == "lstm" else nn.GRU
        self.rnn_type = rnn_type.lower()
        self.encoder = rnn_cls(n_feat, hidden_dim, num_layers, batch_first=True)
        self.to_latent = nn.Linear(hidden_dim, latent_dim)
        self.decoder = rnn_cls(latent_dim, hidden_dim, num_layers, batch_first=True)
        self.to_out = nn.Linear(hidden_dim, n_feat)

    def forward(self, x: torch.Tensor) -> torch.Tensor:
        _, state = self.encoder(x)
        h = state[0] if isinstance(state, tuple) else state     # LSTM 返回 (h, c)
        z = torch.relu(self.to_latent(h[-1]))                   # 取最后一层最后时刻
        z_seq = z.unsqueeze(1).repeat(1, x.size(1), 1)           # (B, L, Z)
        dec, _ = self.decoder(z_seq)
        return self.to_out(dec)

    @torch.no_grad()
    def anomaly_score(self, x: torch.Tensor, agg: str = "topk",
                      topk_ratio: float = 0.25) -> torch.Tensor:
        """逐样本异常分。

        agg="mean"：对全部时间步的重构误差取均值 —— 持续型故障敏感，
                    但一次 10 分钟的瞬时尖峰会被 36 步平均稀释掉；
        agg="topk"：取误差最大的前 k 个时间步求均值（k = ratio × L）——
                    理论上兼顾瞬时突变与持续漂移。
        实际在本数据集上，LSTM 编码器下 topk 与 mean 的 F1 为 0.744 vs 0.726，
        topk 换来更高精确率（0.825）但召回更低（0.677）；换成 GRU 后 topk 的
        召回显著上升（F1 0.806）。结论要靠实测，不要先验地假定。
        """
        rec = self.forward(x)
        step_err = ((rec - x) ** 2).mean(dim=2)              # (B, L)
        if agg == "mean":
            return step_err.mean(dim=1)
        k = max(1, int(round(x.size(1) * topk_ratio)))
        return torch.topk(step_err, k, dim=1).values.mean(dim=1)

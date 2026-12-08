"""Train DamageNet on synthetic renderings and write metrics next to the weights."""
import json
import sys
from pathlib import Path

import torch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))
from casefile.synth import SEVERITIES, render_photo  # noqa: E402
from casefile.vision import DamageNet, to_tensor  # noqa: E402


def dataset(start: int, per_class: int):
    xs, ys = [], []
    for label, sev in enumerate(SEVERITIES):
        for i in range(per_class):
            xs.append(to_tensor(render_photo(sev, start + label * 100_000 + i)))
            ys.append(label)
    return torch.cat(xs), torch.tensor(ys)


def main() -> None:
    torch.manual_seed(7)
    train_x, train_y = dataset(1_000_000, 600)
    test_x, test_y = dataset(9_000_000, 150)
    model = DamageNet()
    opt = torch.optim.AdamW(model.parameters(), lr=6e-3, weight_decay=1e-3)
    sched = torch.optim.lr_scheduler.OneCycleLR(opt, 1.2e-2, total_steps=12 * 38)
    for epoch in range(12):
        model.train()
        for batch in torch.randperm(len(train_y)).split(64):
            x = train_x[batch]
            if torch.rand(1) < .5:
                x = x.flip(3)
            loss = torch.nn.functional.cross_entropy(model(x)[0], train_y[batch])
            opt.zero_grad()
            loss.backward()
            opt.step()
            sched.step()
        model.eval()
        with torch.no_grad():
            pred = model(test_x)[0].argmax(1)
        acc = float((pred == test_y).float().mean())
        print(f"epoch {epoch + 1:2d} loss {loss.item():.3f} holdout {acc:.3f}", flush=True)
    confusion = [[int(((test_y == a) & (pred == b)).sum()) for b in range(4)] for a in range(4)]
    out = ROOT / "models"
    torch.save(model.state_dict(), out / "damage_cnn.pt")
    (out / "metrics.json").write_text(json.dumps({
        "data": "synthetic renderings only", "train_images": len(train_y), "holdout_images": len(test_y),
        "holdout_accuracy": round(acc, 4), "classes": SEVERITIES, "confusion": confusion,
        "parameters": sum(p.numel() for p in model.parameters())}, indent=2))


if __name__ == "__main__":
    main()

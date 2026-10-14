import matplotlib.pyplot as plt

concurrency = [1, 2, 3, 4]
peak_cpu = [17.4, 5.4, 6.2, 5.9]
peak_mem = [440, 429, 436, 438]
peak_bw = [16.23, 20.78, 21.11, 21.73]
failures = [0, 0, 0, 13]

fig, axes = plt.subplots(1, 3, figsize=(13, 4))

axes[0].plot(concurrency, peak_cpu, marker="o", color="#d62728")
axes[0].set_title("Peak CPU (%)")
axes[0].set_xlabel("Concurrent clients")
axes[0].set_xticks(concurrency)

axes[1].plot(concurrency, peak_mem, marker="o", color="#2ca02c")
axes[1].set_title("Peak Memory (MB)")
axes[1].set_xlabel("Concurrent clients")
axes[1].set_xticks(concurrency)

axes[2].plot(concurrency, peak_bw, marker="o", color="#1f77b4")
axes[2].set_title("Peak Bandwidth (Mbps)")
axes[2].set_xlabel("Concurrent clients")
axes[2].set_xticks(concurrency)

for ax, vals in zip(axes, [peak_cpu, peak_mem, peak_bw]):
    for x, y in zip(concurrency, vals):
        ax.annotate(f"{y}", (x, y), textcoords="offset points", xytext=(0, 6), ha="center", fontsize=8)

# Mark where failures started (concurrency=4)
axes[2].axvline(x=4, color="gray", linestyle="--", alpha=0.5)
axes[2].annotate("13 timeouts\nstart here", (4, peak_bw[-1]), textcoords="offset points",
                  xytext=(-55, -25), fontsize=8, color="gray")

fig.suptitle("CS528 HW4 Step 8 — Resource Usage vs. Concurrent Clients (e2-micro web server)")
fig.tight_layout()
fig.savefig("step8-performance-graph.png", dpi=150)
print("saved step8-performance-graph.png")

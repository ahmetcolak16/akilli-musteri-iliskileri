export default function OutcomePreviewView({
  counts,
  total,
  labels,
  colors,
  simulated,
}) {
  const resolved = counts[0] + counts[1];
  return (
    <div className="grid lg:grid-cols-3 gap-5">
      <section className="box lg:col-span-2 space-y-6">
        <h2 className="text-lg font-semibold">
          Onaylanan müdahalelerin dağılımı
        </h2>
        {labels.map((l, i) => (
          <div key={l}>
            <p className="mb-2">
              {l} · {counts[i]}
            </p>
            <div className="h-4 rounded bg-slate-100">
              <div
                className="rounded h-full"
                style={{
                  width: (total ? (counts[i] * 100) / total : 0) + "%",
                  background: colors[i],
                }}
              />
            </div>
          </div>
        ))}
        {simulated && <b>Sentetik senaryo</b>}
      </section>
      <aside className="box space-y-4">
        <h3>Kesinleşen sonuçlarda dönüş oranı</h3>
        <strong className="text-4xl block">
          {resolved
            ? (counts[0] / resolved).toLocaleString("tr-TR", {
                style: "percent",
                maximumFractionDigits: 2,
              })
            : "—"}
        </strong>
        <p>
          {resolved
            ? resolved + " takip sonuçlandı."
            : "Henüz sonuçlanan takip yok."}{" "}
          Bekleyenler orana dahil edilmez.
        </p>
        <p className="text-slate-500">
          Yalnızca onaylanan müdahaleler izlenir. Müdahale yapılmayan aboneler
          bu özete dahil edilmez.
        </p>
      </aside>
    </div>
  );
}

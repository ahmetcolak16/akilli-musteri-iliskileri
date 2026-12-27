import { useEffect, useLayoutEffect, useRef, useState } from "react";
import { createPortal } from "react-dom";
import sampleCsv from "../../../data/examples/demo_subscribers_small.csv?url";

const commonSteps = [
  { id: "upload-tab", target: "#dataUploadTab", event: "tab:dataUpload", title: "Veri yükleme ekranını aç", text: "CSV dosyasındaki abone kayıtları analiz için başlangıç noktamız. Veri Yükle sekmesine tıkla." },
  { id: "choose", route: "dataUpload", target: "#dataUploadDropZone", event: "csv-selected", title: "CSV dosyanı seç", text: "Dosya seç düğmesine bas veya CSV dosyanı işaretli alana sürükle. Örnek veriyi indirerek de uygulayabilirsin." },
  { id: "import", route: "dataUpload", target: "#dataUploadSubmit", fallback: "#dataUploadDropZone", event: "csv-imported", title: "Verileri içe aktar", text: "İçe Aktar düğmesine bas. Sistem geçerli kayıtları kaydeder, hatalı satırları gösterir ve analiz işlemini otomatik başlatır. Yeni bir analiz oluşturduğunu unutma." },
  { id: "analysis", route: "dataUpload", target: ".analysis-status", fallback: "#dataUploadAnalysisStatus", title: "Analizin tamamlanmasını bekle", text: "Müşteri kaybı tahmini, destek mesajı analizi ve müdahale seçimi çalışıyor. Analiz tamamlandığında aboneleri inceleyebilirsin.", wait: true },
  { id: "subscribers-tab", target: "#subscribersTab", event: "tab:subscribers", title: "Abone analizlerine geç", text: "Aboneler sekmesine tıkla. Ayrılma riski yüksek olan aboneleri ve risk sinyallerini burada görebilirsin." },
  { id: "resources", route: "subscribers", target: ".analysis-status", title: "Analiz kaynaklarını tanı", text: "Başlangıç bütçesi toplam kaynağı gösterir. Ayrılan bütçe bekleyen önerilere, harcanan bütçe onaylanan önerilere aittir. Kullanılabilir bütçe ve kalan destek hakkı yeni müdahaleler için serbest olan kaynaklardır." },
  { id: "filters", route: "subscribers", target: "#searchInput", fallback: "#subscribersView h1", title: "Aboneleri bul ve filtrele", text: "İsim veya risk sinyaliyle ara. İnceleme durumu, risk düzeyi, sıralama, son giriş, karar, mesaj sınıfı ve iptal niyeti filtreleriyle listeyi daraltabilirsin. Dilediğin filtreyi dene." },
  { id: "select", route: "subscribers", target: "#subscriberListBody .subscriber-row", fallback: "#subscriberTableViewport", event: "detail-ready", title: "Bir aboneyi incele", text: "Listeden bir aboneye tıkla. Sağdaki ayrıntı paneli açılacak ve inceleme durumu otomatik kaydedilecek. Müdahale önerisi bulunan bir abone seçebilirsin." },
  { id: "risk", route: "subscribers", target: "#detailPanel .detail-risk", fallback: "#subscribersView h1", title: "Riskin nedenini anla", text: "Ayrılma olasılığı tahmini modelden gelir. Altındaki risk sinyalleri, abonenin neden riskli görüldüğünü açıklar." },
  { id: "signals", route: "subscribers", target: "#detailPanel .detail-section", fallback: "#detailPanel .detail-header", title: "Destek mesajını değerlendir", text: "Son destek mesajını, mesaj sınıfını ve iptal niyetini incele. Bu bilgiler müşterinin neden ayrılmak isteyebileceğini anlamana yardımcı olur." },
  { id: "loyalty", route: "subscribers", target: "#detailPanel .detail-metrics", fallback: "#detailPanel .detail-header", title: "Sadakat göstergelerini incele", text: "Kullanım sürekliliği, abonelik süresi, ödeme düzeni ve sadakat puanı müşterinin davranışını daha kapsamlı değerlendirmeni sağlar." },
  { id: "recommendation", route: "subscribers", target: "#detailPanel .detail-recommendation", fallback: "#detailPanel .detail-header", title: "Müdahale önerisini değerlendir", text: "Sistem kaynak kısıtları ve risk sinyallerine göre uygun müdahaleyi seçer. Önerinin gerekçesini oku ve abone için uygunluğunu değerlendir." },
];

const decisionStep = {
  id: "decision", route: "subscribers", target: "#detailPanel .detail-actions",
  fallback: "#detailPanel .detail-recommendation", event: "decision-recorded",
  title: "Müdahale kararı ver",
  text: "Öneriyi gerçekten uygulamak istiyorsan Onayla, uygun bulmuyorsan Reddet. Karar kesindir; dört saniye içinde aynı düğmeye tekrar basman gerekir. Sadece öğrenmek istiyorsan bu adımı atlayabilirsin. Öneri yoksa veya karar verilmişse başka bir abone seç.",
};
const adminDecision = {
  id: "decision", route: "subscribers", target: "#detailPanel .detail-recommendation",
  title: "Müdahale yetkisini tanı", text: "Müdahale kararını Müşteri İlişkileri Yetkilisi verir. Sistem yöneticisi risk ve önerileri inceleyebilir; bu rol ile onay veya ret işlemi yapılamaz.",
};
const resultSteps = [
  { id: "outcomes-tab", target: "#interventionsTab", event: "tab:interventions", title: "Müdahaleleri takip et", text: "Müdahale Sonuçları sekmesini aç. Onaylanan müdahalelerin durumları burada izlenir. Reddedilen öneriler takip kaydı oluşturmaz." },
  { id: "followup", route: "interventions", target: "#interventionsView .followup-summary", fallback: "#interventionsView h1", event: "followup-opened", title: "Takip ayrıntılarını aç", text: "Bir müdahale kartındaki Takip ayrıntıları düğmesine bas. Başlangıç, bitiş, giriş sayısı ve yeniden abone olma bilgilerini incele. Henüz onaylanan bir müdahale yoksa adımı atlayabilirsin." },
  { id: "preview-tab", target: "#outcomePreviewTab", event: "tab:outcomePreview", title: "Sonuç önizlemeyi aç", text: "Sonuç Önizleme sekmesine tıkla. Onaylanan müdahaleler üzerinden toplam sonuçları ve geri dönüş oranını inceleyebilirsin." },
  { id: "preview", route: "outcomePreview", target: "#outcomePreviewView .box", fallback: "#outcomePreviewView h1", title: "Sonuçları yorumla", text: "Geri dönen, dönmeyen ve sonucu beklenen abonelerin dağılımını gör. Geri dönüş oranına yalnızca kesinleşen sonuçlar dahil edilir. Sentetik senaryo sonuçları gerçek ticari başarı anlamına gelmez." },
];
const adminSteps = [
  { id: "management-tab", target: "#systemManagementTab", event: "tab:systemManagement", title: "Sistem yönetimini aç", text: "Sistem Yönetimi sekmesinde kullanıcı hesaplarını ve uygulama ayarlarını yönetebilirsin." },
  { id: "management", route: "systemManagement", target: "#systemManagementView .box", fallback: "#systemManagementView h1", title: "Hesaplar ve ayarlar", text: "Kullanıcıların aktiflik durumunu, oturum süresini ve bildirim tercihlerini burada yönet. Ayarları yalnızca gerçekten değiştirmek istediğinde kaydet." },
];
const STAFF_STEPS = [...commonSteps, decisionStep, ...resultSteps];
const ADMIN_STEPS = [...commonSteps, adminDecision, ...resultSteps, ...adminSteps];

function visibleTarget(selector) {
  if (!selector) return null;
  return Array.from(document.querySelectorAll(selector)).find(
    (element) => element.getClientRects().length && getComputedStyle(element).visibility !== "hidden",
  ) || null;
}

function spotlightRect(element) {
  const rect = element.getBoundingClientRect();
  const scroller = element.closest("main");
  const clip = scroller?.getBoundingClientRect();
  const padding = 5;
  const left = Math.max(3, rect.left - padding, clip?.left ?? 0);
  const top = Math.max(3, rect.top - padding, clip?.top ?? 0);
  const right = Math.min(window.innerWidth - 3, rect.right + padding, clip?.right ?? Infinity);
  const bottom = Math.min(window.innerHeight - 3, rect.bottom + padding, clip?.bottom ?? Infinity);
  if (right <= left || bottom <= top) return null;
  return { left, top, width: right - left, height: bottom - top };
}

function locatePopover(rect, width, height) {
  const gap = 14, edge = 12;
  const vw = window.innerWidth, vh = window.innerHeight;
  const clamp = (v, max) => Math.max(edge, Math.min(v, Math.max(edge, max - edge)));
  if (!rect) return { left: clamp((vw - width) / 2, vw - width), top: clamp((vh - height) / 2, vh - height) };
  const right = rect.left + rect.width, bottom = rect.top + rect.height;
  const candidates = [
    { fits: vw - right >= width + gap + edge, left: right + gap, top: rect.top },
    { fits: rect.left >= width + gap + edge, left: rect.left - width - gap, top: rect.top },
    { fits: vh - bottom >= height + gap + edge, left: rect.left, top: bottom + gap },
    { fits: rect.top >= height + gap + edge, left: rect.left, top: rect.top - height - gap },
  ];
  const best = candidates.find((candidate) => candidate.fits) ||
    { left: rect.left < vw / 2 ? vw - width - edge : edge, top: vh - height - edge };
  return { left: clamp(best.left, vw - width), top: clamp(best.top, vh - height) };
}

export default function GuidedTour({ admin, activeTab, available, signal, onNavigate, onClose }) {
  const steps = admin ? ADMIN_STEPS : STAFF_STEPS;
  const [index, setIndex] = useState(-1);
  const [importOutcome, setImportOutcome] = useState(null);
  const [geometry, setGeometry] = useState({ rect: null, position: null });
  const cardRef = useRef(null);
  const titleRef = useRef(null);
  const lastSignal = useRef(signal);
  const step = steps[index];
  const welcome = index < 0;
  const finished = index >= steps.length;

  function goTo(nextIndex) {
    const next = steps[nextIndex];
    if (nextIndex <= index) setImportOutcome(null);
    setIndex(nextIndex);
    if (next?.route && activeTab !== next.route) onNavigate(next.route);
  }

  useEffect(() => {
    if (signal === lastSignal.current) return;
    lastSignal.current = signal;
    if (["csv-selected", "csv-imported"].includes(signal?.type)) setImportOutcome(null);
    if (step?.id === "import") {
      if (signal?.type === "csv-already-imported") setImportOutcome("duplicates");
      if (signal?.type === "csv-import-incomplete") setImportOutcome("incomplete");
    }
    if (step?.event && signal?.type === step.event) goTo(index + 1);
  }, [signal, step, index]);

  useEffect(() => {
    if (step?.id === "import" && importOutcome === "duplicates" && available) {
      goTo(steps.findIndex((item) => item.id === "subscribers-tab"));
    }
  }, [step, importOutcome, available]);

  useEffect(() => {
    if (welcome || finished) titleRef.current?.focus({ preventScroll: true });
  }, [welcome, finished]);

  useEffect(() => {
    function escape(event) {
      if (event.key === "Escape" && !event.defaultPrevented) onClose();
    }
    document.addEventListener("keydown", escape);
    return () => document.removeEventListener("keydown", escape);
  }, [onClose]);

  useLayoutEffect(() => {
    let lastTarget = null;
    let frame = 0;
    function measure() {
      const target = finished
        ? visibleTarget("#helpToggle")
        : visibleTarget(step?.target) || visibleTarget(step?.fallback);
      if (target && target !== lastTarget) {
        lastTarget = target;
        // Reveal the element once when entering the step, then respect user scrolling.
        target.scrollIntoView({ block: "nearest", inline: "nearest", behavior: "instant" });
      }
      const rect = target ? spotlightRect(target) : null;
      const card = cardRef.current;
      if (!card) return;
      const width = card.offsetWidth, height = card.offsetHeight;
      const position = locatePopover(rect, width, height);
      setGeometry((old) => {
        const next = { rect, position };
        return JSON.stringify(old) === JSON.stringify(next) ? old : next;
      });
    }
    function schedule() {
      cancelAnimationFrame(frame);
      frame = requestAnimationFrame(measure);
    }
    measure();
    const observer = new MutationObserver(schedule);
    const root = document.getElementById("root");
    if (root) observer.observe(root, { childList: true, subtree: true, attributes: true });
    const resize = new ResizeObserver(schedule);
    if (cardRef.current) resize.observe(cardRef.current);
    if (root) resize.observe(root);
    window.addEventListener("resize", schedule);
    window.addEventListener("scroll", schedule, true);
    return () => {
      observer.disconnect();
      resize.disconnect();
      window.removeEventListener("resize", schedule);
      window.removeEventListener("scroll", schedule, true);
      cancelAnimationFrame(frame);
    };
  }, [index, activeTab, available, step, finished]);

  const routeMismatch = step?.route && step.route !== activeTab;
  const waiting = step?.wait && !available;
  const useExisting = available && ["choose", "import", "analysis"].includes(step?.id);
  const progress = welcome ? 0 : finished ? 100 : ((index + 1) / steps.length) * 100;

  return createPortal(
    <div className={`tour-layer ${welcome || finished ? "tour-intro" : ""}`}>
      {geometry.rect && (step || finished) ? <div className="tour-spotlight" style={geometry.rect} /> : <div className="tour-backdrop" />}
      <div
        ref={cardRef}
        className="tour-card"
        style={geometry.position || undefined}
        role="dialog"
        aria-modal="false"
        aria-labelledby="tour-title"
        aria-describedby="tour-description"
      >
        <div className="tour-topline">
          <span className="tour-label">{welcome ? "Uygulama rehberi" : finished ? "Eğitim tamamlandı" : `Adım ${index + 1} / ${steps.length}`}</span>
          <button type="button" className="tour-close" aria-label="Rehberi kapat" onClick={onClose}>
            <svg viewBox="0 0 24 24" width="18" height="18" fill="none" stroke="currentColor" strokeWidth="1.8" aria-hidden="true"><path d="m6 6 12 12M18 6 6 18" strokeLinecap="round"/></svg>
          </button>
        </div>
        <div className="tour-progress" role="progressbar" aria-label="Eğitim ilerlemesi" aria-valuemin={0} aria-valuemax={100} aria-valuenow={Math.round(progress)}>
          <div style={{ width: `${progress}%` }} />
        </div>
        <div aria-live="polite" className="tour-content">
          <h2 id="tour-title" ref={titleRef} tabIndex={-1}>{welcome ? "Akıllı Müşteri İlişkileri’ne hoş geldin" : finished ? "Uygulamayı kullanmaya hazırsın!" : step.title}</h2>
          <p id="tour-description">{welcome
            ? "Veri yüklemeden abone analizine, müdahale kararından sonuç takibine kadar uygulamayı adım adım öğren. İşaretlenen alanları kullanabilir veya dilediğin adımı atlayabilirsin."
            : finished
              ? "Rehberin tüm adımlarını gezdin. İhtiyaç duyduğunda üst menüdeki soru işareti simgesinden tekrar açabilirsin."
              : step.text}</p>
          {welcome && <p className="tour-note">Eğitim gerçek uygulama üzerinde ilerler. Veri yükleme ve müdahale işlemleri ancak sen onayladığında gerçekleşir.</p>}
          {!welcome && !finished && step.id === "choose" && <a className="tour-link" href={sampleCsv} download="demo_subscribers_small.csv">Sentetik örnek CSV indir</a>}
          {!welcome && !finished && routeMismatch && <button type="button" className="secondary tour-open-screen" onClick={() => onNavigate(step.route)}>İlgili ekranı aç</button>}
          {importOutcome === "duplicates" && step?.id === "subscribers-tab" && <p className="tour-note">Bu CSV dosyasındaki kayıtlar zaten sistemde mevcut. Yeni analiz oluşturulmadı. Rehbere mevcut analizle devam edebilirsin.</p>}
          {importOutcome === "duplicates" && step?.id === "import" && <p className="tour-note">Kayıtlar daha önce içe aktarılmış. Hazır bir analiz bulunmuyorsa başka bir CSV dosyası seç veya önceki bir analizi aç.</p>}
          {importOutcome === "incomplete" && step?.id === "import" && <p className="tour-note">Yeni analiz başlatılamadı. Aktarım sonucundaki hataları incele ve farklı bir dosya seç. Hazır bir analiz varsa onunla da devam edebilirsin.</p>}
          {welcome && <p className="tour-action-hint">İstenen işlemleri tamamladığında rehber otomatik ilerler.</p>}
          {waiting && <p className="tour-note">Analiz tamamlanmadıysa durum çubuğunu kontrol et.</p>}
          {useExisting && <button type="button" className="secondary tour-existing" onClick={() => goTo(steps.findIndex((item) => item.id === "subscribers-tab"))}>Mevcut analizle devam et</button>}
        </div>
        <div className="tour-footer">
          {welcome ? <>
            <button className="tour-text-button" type="button" onClick={onClose}>Şimdi değil</button>
            <button className="primary" type="button" onClick={() => goTo(0)}>Eğitime başla</button>
          </> : finished ? <>
            <button className="tour-text-button" type="button" onClick={() => goTo(0)}>Baştan başla</button>
            <button className="primary" type="button" onClick={onClose}>Bitir</button>
          </> : <>
            <button className="secondary" type="button" onClick={() => goTo(index - 1)}>Geri</button>
            {step.event || waiting
              ? <button className="tour-text-button ml-auto" type="button" onClick={() => goTo(index + 1)}>Adımı atla</button>
              : <button className="primary ml-auto" type="button" onClick={() => goTo(index + 1)}>Devam</button>}
          </>}
        </div>
      </div>
    </div>,
    document.body,
  );
}

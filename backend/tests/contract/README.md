# Ortak sözleşme dosyaları

Ortak ekip paketi v1.3, `referans/` klasöründeki `hedef_openapi.json` (sözleşme 1.2 taslağı), `hatalar.json` ve
`ornekler.json` dosyalarının değiştirilmemiş kopyasıdır. Testler API yanıtlarını bu şemayla
doğrular. Sözleşme güncellenirse dosyalar paketten yeniden kopyalanır; elle düzenlenmez.

## Son analiz uzantısı

Orijinal 15 işlem korunmuştur. Yerel entegrasyon sözleşmesine `GET /api/analyses/latest` eklenmiştir. Geçerli oturum gerekir; analiz yoksa `analysis_id: null`, varsa son analizin metin kimliği döner. Ortak ekip paketinin sonraki revizyonunda bu ek işlem de yer almalıdır.

# React ve FastAPI bağlantısı

Kaynak dal feat/system-management · 4117051. Bu paket React kaynaklarını içerir. API, model ve PostgreSQL ayrı çalışır. GitHub'a yükleme veya birleştirme yapılmadı.

## Kurulum

1. Mevcut dalınızı yedekleyin. ZIP'i ayrı klasöre çıkarın. Aynı dal üzerinde çalışıyorsanız frontend klasörünü bu sürümle değiştirin. Kök README ve diğer ekip klasörlerini koruyun.
2. Backend için PR #11 ve önceki #10, #6 kodlarını kullanın. PR #7'nin temel şemasını, uygulama rolünü ve V001–V005 geçişlerini kurun. Backend README adımlarıyla DATABASE_URL ayarını ve yetkili, admin parolalarını oluşturun. Gerçek analiz için PR #4 ve eğitilmiş model gerekir. Yalnız bağlantı denemesinde backend .env içinde ANALYZER=fake seçilebilir. Bu durumda da PostgreSQL gereklidir.
3. Backend sanal ortamı etkinse backend dizininde `python -m app` ile API'yi 127.0.0.1 üzerinde 8000 portunda başlatın.
4. Yeni terminalde Node 22.22.1 veya uyumlu güncel sürümle çalıştırın.

```powershell
cd frontend
npm ci
npm test
npm run build
npm run dev
```

Tarayıcıda http://localhost:5173 açın. Vite üzerinden /api istekleri aynı adresten iletilir. Yayın ortamında da HTTPS ve /api yönlendirmesi gerekir. Parolalar React içinde tutulmaz.

## Kullanım

- Yetkili hesabıyla giriş yapın. Veri Yükle ekranında CSV seçip İçe Aktar'a basın. Analiz numarasını saklayın. Tekrarlanan dosyada yeni kayıt yoksa numara üretilmez. Önceki çalışmayı numarasıyla açabilirsiniz.
- Analiz tamamlandığında Aboneleri göster'e basın. Detayın görünmesi inceleme kaydı oluşturur. Karar için aynı düğmeye dört saniye içinde iki kez basın. Kararın geri alınması yoktur.
- Takip yalnız onayda açılır. Sonuçlar API'den gelir. Önizlemede dönüş oranı yalnız kesinleşenler üzerinden hesaplanır. API karşılaştırma grubu sunmadığı için eski örnek kontrol grubu ve etki farkı kaldırıldı.
- Yönetim için admin hesabına geçin. Sistem yöneticisi müdahale kararı veremez.

## Kontrol listesi

H1–H6 kapsamında yerel örnek veri kaynakları kaldırıldı. Oturum, yükleme, analiz durumu, filtreli liste, detay, inceleme, karar, takip ve yönetim bağlandı. Sağlık denetimi için /api/health kullanılabilir. Her sayfa 6 abone veya takip gösterir. Hesap bazında son analiz numarası sekme belleğinde saklanır.

H7 için tarayıcı denemesinde görev akışları teknik olarak kontrol edildi. Gerçek kullanıcıyla kullanılabilirlik değerlendirmesi ve gerçek ML ile Laya süreleri ayrıca ölçülmeli. Ortak testte boş bir deneme veritabanı kullanın. Aynı abone ve tarih tekrar içe aktarılmaz.

### Son test kaydı

Chromium, Vite preview, FastAPI #11, PostgreSQL 16.2 ve #7 şeması kullanıldı. Backend örnek analizörle çalıştı. Derleme ve 30 sözleşme kontrolü geçti.

- Karma yükleme, 6+3 sayfalama, detay öncesinde inceleme isteği olmaması ve açılışta PUT doğrulandı.
- Dört saniye aşımında karar gitmedi. Çift tıkla tek onay ve bekleyen takip, ayrı kayıtta ret görüldü.
- Aynı CSV yeniden yüklendiğinde 0 kabul, ayar güncellemesinde 45 dakika ve pasife alınan hesabın girişinde 403 görüldü.
- Tarayıcıda ayrıca kontrollü örnek takip yanıtıyla 3 geri döndü, 1 dönmedi, 1 bekliyor dağılımında %75 doğrulandı.
- 1.000 satır için yükleme yanıtı 0,093 sn, başlangıçtan ilk listenin görünmesine 1,606 sn. İlk iki sayfada 30 geçiş için tıklamadan satır görünümüne P95 0,205 sn. Bunlar tek yerel deneme ölçümleridir.

# Modül 4 geliştirme günlüğü

Her çalışma için tarih, değişiklik, gerekçe, doğrulama ve açık kalan noktaları ekleyin. Commit oluşturulunca ilgili kimliği kaydedin.

## 29 Kasım 2026

### Kamera kaydı oynatma

- **Değişiklik:** M3 kamera kaydı ve normalize M4 örnekleri için yerel panel, bina görünümü, grafikler ve tepe/RMS hesabı eklendi.
- **Gerekçe:** Bağımsız M4 demosunda dosyadan ölçüm yüklemeyi ve işaret kaybını göstermek.
- **Doğrulama:** Dört otomatik test geçti. Tarayıcıda dosya seçme provası açık.
- **Commit:** `fa3388b` (`STRATA`).

### Sentetik kayıt etiketi

- **Değişiklik:** Normalize dosyadaki tüm ölçüm örnekleri sentetikse panel durum satırında “Sentetik normalize M4 kaydı” gösteriliyor. Sentetik kayıttan oynatılan örneklerde de etiket korunuyor. Karışık dosya genel etiketle gösteriliyor.
- **Gerekçe:** Demoda hazır örnek dosyanın kaynağını, özellikle tekrar oynatma sırasında, ekranda açıkça belirtmek.
- **Doğrulama:** `node --test M4-digital-twin/tests/recording.test.cjs` ile beş test geçti. Yeni test sentetik arşiv, tekrar oynatma ve karışık kaynak durumunu kontrol ediyor.
- **Açık:** Tarayıcıda `examples/normalized_mock.jsonl` dosyasını seçip durum satırındaki etiketi doğrula.
- **Commit:** `fix(m4): label synthetic recordings in playback`.

### Tarayıcı provası

- **Gerekçe:** Otomatik testlerin yanında dosya seçiciden panel durum satırına kadar demo akışını doğrulamak.
- **Doğrulama:** Yerel HTTP sunucusundan panel açıldı. Tarayıcıda `examples/normalized_mock.jsonl` seçildi. Durum satırı “Sentetik normalize M4 kaydı · 3 geçersiz · 0 senkron dışı · 0 veri olmayan kanal” gösterdi. Beş otomatik test de geçti.
- **Açık:** Ayrı kamera dosyasını seçip zaman çubuğunda 100, 400 ve 500 ms noktalarını sunum bilgisayarında prova et.

## 30 Kasım 2026

### Kamera kaydının tarayıcı provası

- **Gerekçe:** Dosya seçimi, zaman çubuğu ve eksik kamera ölçümünün panelde gösterilmesini doğrulamak.
- **Doğrulama:** Yerel panelde `examples/cv_mock.jsonl` dosyası açıldı. Üçüncü kat 100 ms’de 8 mm, 400 ms’de eksik, 500 ms’de tekrar 8 mm göründü. Taban tepe/RMS değerleri 10/7,07 mm, çatı değerleri 8/6,53 mm olarak gösterildi. İvme metriği boş kaldı.
- **Açık:** Sunum bilgisayarı farklıysa aynı kısa akışı o bilgisayarda da çalıştır.

### Kanal bazında veri durumu

- **Değişiklik:** Durum satırı geçerli, senkron örneği olmayan kanalların sayısı yerine adlarını gösteriyor. Geçersiz ve senkron dışı örnek sayaçları görünür.
- **Gerekçe:** Kamera kaydı açıldığında ivme grafiğinin neden boş olduğunu doğrudan panelde göstermek.
- **Doğrulama:** Beş otomatik test geçti. Node ortamında dosya seçimi işleyicisine iki depo örneği verildi. Kamera kaydında “geçerli veri yok (Çatı ivmesi)”, normalize kayıtta “tüm kanallarda geçerli veri var” gösterildi.
- **Açık:** Yeni durum metnini tarayıcıda demo provasında kontrol et.

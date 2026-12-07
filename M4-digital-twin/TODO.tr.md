# Digital Twin and Analytics - yapılacaklar listesi

English: [TODO.md](TODO.md)

Son güncelleme: 4 Aralık 2026. Demo 4 Aralık, final 30 Aralık.

Mock simülasyon, replay ve OFF/ON kayıtları çalışıyor ve testlerden geçiyor. Eksiklerin
çoğu gerçek veriyle ilgili ve diğer modüllere bağlı. Her modülden ne beklediğimiz ve
nasıl koordine olmayı planladığımız [EXPECTATIONS.tr.md](EXPECTATIONS.tr.md) dosyasında;
açık sorular burada kısaca tekrar ediliyor.

## Diğer modülleri bekleyenler

### M1 (stabilizatör ve sarsıntı)

Repoda henüz M1'den bir şey yok (`M1-hardware/` içinde yalnızca README var).

- [ ] Durum kaydının formatı: stabilizatör durumu, sahne konumu, limit ve arıza bayrakları
- [ ] Sarsıntı programı: OFF ve ON koşuları için aynı program tekrarlanabiliyor mu?
- [ ] Program açıklamasıyla birlikte `shake_started` / `shake_stopped` olayları
- [x] Sahnenin mutlak konumu: kameranın FLOOR_1 marker'ı (kat 1 sahneye sabit)
- [ ] Port (5001 önerildi) ve 30 saniyelik örnek dosya
- [ ] M1'in güncel çalışmasını kendi klasörüne pushlaması, ortak format arayabilmemiz için

Bunlar gelene kadar canlı modda stabilizatör "UNKNOWN" görünür, bir koşunun girdisi
de "Module 1 tarafından ayarlandı, bildirilmedi" diye yazılır.

### M2 (IMU sensörleri)

İlk kayıt geldi (`test-data/m2/imu_capture.ndjson`): bizim formatımızda, 100 Hz,
18,6 sn, MPU-6500 ve dahili 92 Hz alçak geçiren filtresi belirtilmiş. Yalnızca BASE
bağlıydı, diğer sensörler "disconnected" olarak geliyor. Kayıtta `BASE`, `STAGE`,
`FLOOR_1`, `FLOOR_3` adları kullanılmış; M2'ye `BASE`, `STAGE`, `FLOOR_2`, `FLOOR_3`
kullanmaları söylendi.

- [x] `EXPECTATIONS.tr.md` bölüm 3'teki formata uyuluyor
- [x] Örnekleme hızı (100 Hz), ölçüm aralığı (±4 g) ve filtre bildirildi
- [ ] Dört sensör bağlı ve anlaşılan adlarla
- [ ] +X yönü donanımda kontrol edildi (kayıtta "not yet defined" yazıyor)
- [ ] Hem sahneye hem kat 1'e sensör takılı bir kontrol koşusu: ikisinin birlikte
      hareket ettiğini göstermek için
- [ ] Port (5002 önerildi) ve tüm sensörlerle, bir senkron vuruşu içeren 30 saniyelik kayıt

### M3 (kamera)

Beş test koşusu geldi (`M3-computer-vision/results/`, `test-data/m3/` klasörüne
kopyalandı). Beşi de panelimizde tek bir kayıt reddedilmeden okunuyor.

- [x] M3'ün önerisindeki formata uyuluyor; okuyucumuz olduğu gibi kabul ediyor
- [x] Kare hızı: 30 fps
- [ ] Zaman yalnızca videonun başına göre: kamera ve IMU verisini karşılaştırmak için
      senkron vuruşu (ya da aynı bilgisayar) gerekiyor
- [ ] TCP üzerinden canlı gönderim (port 5003): M3 tarafında henüz yok
- [ ] Hızlı hareket: hareketin büyük kısmı marker'lar geçersizken oluyor (hareket
      bulanıklığı), yani hızlı sarsıntı iyi ölçülemiyor. Daha kısa pozlama ya da daha
      fazla ışık?
- [ ] "reference_lost" durumunda bütün değerlerin geçersiz sayılması doğru mu?
- [ ] Sıfır noktası nasıl alınıyor: her denemenin başında mı, sabit bir referansa göre mi?

### Bütün grup

- [ ] Saatler nasıl eşleştirilecek: aynı bilgisayar, senkron vuruşu ya da zaman sorgusu
- [ ] +X herkes için aynı fiziksel yön olmalı
- [ ] Demo bilgisayarındaki portlar ve adresler

## Bizim taraf

3 Aralık'tan beri yapılanlar:

- [x] Sahne ve kat 1 tek katman yapıldı ("stage / floor 1"), üst üste iki dikdörtgen
      olarak çiziliyor; M2 sensörleri BASE, STAGE, FLOOR_2, FLOOR_3
- [x] M2 dosya okuyucusu (`adapters/imu.py`); replay'de kullanılıyor, canlıya
      bağlanması sonraya bırakıldı
- [x] `test-data/` klasörü: M3'ün ve M2'nin gerçek test çıktıları, Replay'de listeden
      seçiliyor (yol yazmak gerekmiyor); göreli replay yolları her klasörden çalışıyor
- [x] Mock girdisi olarak üç gerçek deprem kaydı (İzmit 1999, Kahramanmaraş 2023,
      İstanbul 2025); step, kısa darbe, sabit kayma, hareketsiz, testere, üçgen ve kare
      menüden kaldırıldı (yalnızca doğrulama için duruyor)
- [x] OFF/ON bölümü: "reduction over time" grafiğinde her kat için bir çizgi ve
      açılıp kapanabilen lejant, "ideal reduction" çizgisi, OFF/ON grafiği için katman
      seçimi, ayrıntılar yan karta taşındı
- [x] Sunum için ekran görüntüleri (`screenshots/`)
- [x] Katman başına kamera + IMU birleştirme (`app/fusion.py`): kamera kareleri
      arasında IMU ivmesinin iki kez integrali alınıyor, kamera kaymayı düzeltiyor ve
      IMU sapması öğreniliyor; 3D görünüm birleşik konumu kullanıyor; karşılaştırma
      kartı; mock'ta "realistic sensor errors" anahtarı; S20 senaryosu
- [ ] Stabilizör OFF/ON: kat başına ivme azalması ve çatı/taban ivme oranı
- [ ] Fourier görünümü: girdi dalgasının frekans bileşenlerine ayrılması, her katın
      spektrumu, transfer fonksiyonu ve doğal frekans

30 Kasım - 3 Aralık arasında yapılanlar:

- [x] Simülasyon açılışta Space'i bekliyor; R t = 0'a döndürüyor
- [x] Mock ekranı sadeleştirildi (mock'ta kayıt düğmeleri ve durum etiketleri yok)
- [x] OFF/ON kayıtları: oluşturma, OFF ve ON koşularını kaydetme, yükleme, oynatma, karşılaştırma
- [x] Koşular sarsıntının başladığı anda hizalanıyor ve aynı uzunluğa kesiliyor
- [x] Her koşunun girdi dalgası saklanıyor; OFF ve ON girdileri farklıysa uyarı
- [x] `records/example_mock` altında örnek mock kayıt
- [x] Bütün modüller için tek beklentiler belgesi (`EXPECTATIONS.tr.md`)

Demodan önce ya da hemen sonra:

- [ ] Demoyu sunum bilgisayarında baştan sona prova etmek
- [ ] Demo bilgisayarında projeyi iCloud Masaüstü klasöründen çıkarmak (iCloud
      dosyaları buluta taşıyor, sunucu geç açılıyor; başlatıcı beklemeyi bıraktığı için
      tarayıcı sekmesi açılmıyor)
- [ ] Replay'de oynatılan M3 ya da M2 test dosyası "recorded synthetic" diye
      etiketleniyor; "recorded live" olmalı
- [ ] Replay bitince kaynak "disconnected" görünüyor; "finished" olmalı
- [x] 2D ön görünüm yerine 3D yapı görünümü (Enes); döndürme yönü ve trackpad zoom düzeltildi

Veri formatları gelince:

- [ ] M2 okuyucusunu canlı moda bağlamak (port 5002)
- [ ] M1 okuyucusunu yazmak; OFF ve ON koşularını taban sinyalinden başlangıç
      bulmak yerine M1'in sarsıntı başlangıç/bitiş olaylarıyla hizalamak
- [ ] Karşılaştırmaya iki oran eklemek: sahne ÷ taban (stabilizatörün etkisi) ve
      çatı ÷ sahne (yapının tepkisi)
- [ ] Vuruş tespiti ya da zaman sorgusuyla saat eşleştirme
- [ ] 250 ms boşluk, %60 kapsama ve %25 girdi uyumu sınırlarını gerçek kayıtlarla
      yeniden ayarlamak. Şimdiki değerler tahmin.

Finalden önce (30 Aralık):

- [ ] Gerçek donanımda OFF ve ON koşuları kaydedip karşılaştırmak
- [ ] Ölçülen gecikmeyi ve kare hızını rapora eklemek (henüz ölçülmedi)
- [ ] Doğrulama planında hâlâ "kısmi" ya da "mümkün değil" olan maddeleri kapatmak

## Bilinen eksikler

- Gerçek sistemde OFF ve ON iki ayrı koşu. Sarsıntı hiçbir zaman tam aynı olmaz, bu
  yüzden iki koşunun taban girdisi sonuçla birlikte her zaman gösteriliyor.
- Sarsıntının başlangıcı taban sinyalinden bulunuyor (en büyük sapmanın %15'ini aşan
  ilk hareket). M1'in başlangıç/bitiş olayları bunun yerini alacak.
- Gecikme, titreşim (jitter) ve gerçek örnekleme hızı ölçülmedi, çünkü henüz canlı
  bağlı gerçek bir kaynak yok.
- Mock modda stabilizatör bir kazanç ve bir gecikmeden oluşan basit bir model. Gerçek
  motorun davranışını temsil etmiyor; gösterdiği azalmalar ideal durum değerleri.
  Gerçek sistemin belirgin şekilde daha kötü yapması bekleniyor.
- Gerçek deprem kayıtları seçilen genliğe en büyük yer değiştirmelerine göre
  ölçekleniyor, ivmeye göre değil; zaman ölçekleri maketin boyutuna göre
  sıkıştırılmıyor.

# Digital Twin and Analytics - kullanım kılavuzu

English: [USAGE.md](USAGE.md)

Bu dosya Digital Twin and Analytics panelinin nasıl çalıştırıldığını ve içinde neler olduğunu anlatıyor.
Eksikler ve diğer modüllerden beklediklerimiz için `TODO.tr.md` dosyasına bakın.

## Kurulum

Sadece Python 3.10 veya üstü lazım. Ek paket yok, internet gerekmiyor.

```sh
cd M4-digital-twin
python3 -m app
```

Sonra tarayıcıda `http://127.0.0.1:8765` adresini açın. Simülasyon kendiliğinden
başlamaz: Space'e (ya da ▶ düğmesine) basana kadar en üstte "READY" bandı bekler.
Sunucuyu kapatmak için terminalde Ctrl+C.

Port doluysa başka port verin: `python3 -m app --port 9000`

## Üç çalışma modu

Panelin sağındaki "Mode" kartından ya da komut satırından seçilir.

**Mock simulation (varsayılan).** Sensör gerekmez. Taban hareketi bizim seçtiğimiz bir
dalgadan üretilir, stabilizör de basit bir modelle simüle edilir. Ekranın üstünde
sol üstte sürekli "MOCK SIMULATION" etiketi durur, yani bu veriyi gerçek ölçüm sanmak
mümkün değil.
Hocaya modülü tek başına göstermek için bu mod kullanılır.

**Live.** Veri gerçekten diğer modüllerden gelir. Şu an canlı olarak sadece M3
(kamera) okunuyor. M1 ve M2 bağlanabiliyor ama gelen kayıtlar yorumlanmadan
saklanıyor: M1'in formatı henüz belli değil, M2 okuyucusu ise şimdilik sadece M2
dosyalarını oynatmak için kullanılıyor (canlı moda bilerek henüz bağlanmadı).

```sh
python3 -m app --live --m3 127.0.0.1:5003
```

**Replay.** Daha önce kaydedilmiş bir dosyayı tekrar oynatır. Panelde **Data source →
Replay (file)** seçin; altında bir **Replay file** listesi açılır. Listede:

- **Module 3 · camera:** M3'ün beş test koşusu (durgun, bilinen hareket, hızlı
  hareket, kat marker'ı kaybı, referans marker'ı kaybı),
- **Module 2 · IMU:** M2'nin IMU kaydı,
- **Examples:** bizim küçük sentetik örnek dosyalarımız.

Bir dosyaya tıklayınca hemen yüklenir; oynatmak için Space'e basın. En alttaki
**Other file (type a path)…** ile herhangi bir yol girilebilir. `test-data/` içine
konan `.jsonl` ya da `.ndjson` dosyası sayfa yenilenince listede çıkar. Komut
satırından:

```sh
python3 -m app --replay test-data/m3/Hizli_Hareket.jsonl
python3 -m app --replay examples/normalized_mock.jsonl --speed 0.5
```

## Ekranda neler var

Üst kısım:

- Solda düzeneğin 3D modeli: masa, alt taban ve stopları, motorlu üst sahne, kat 1
  (sahneye sabit), kat 2 ve çatı; kamera marker'ları ve IMU noktaları da çizili. Her
  katman ölçülen X konumuyla hareket eder, katlar birbirinden uzaklaştıkça direkler
  eğilir. Fareyle sürükleyerek 360° döndürülür, kaydırarak ya da iki parmakla
  sıkıştırarak (pinch) zoom yapılır (ok tuşları ve + / − da çalışır); **Reset view**
  başa döndürür. Verisi olmayan katman kesikli çerçeve olarak çizilir. Geometri ve
  hareket sınırları temsilîdir; hareket çizili sınırı aşarsa başlıkta "visual travel
  limited" yazar, grafikler ölçülen değerleri korur.
- Ortada yer değiştirme grafiği (mm) ve ivme grafiği (m/s²). Son 20 saniyeyi gösterir.
  Veri kesilen yerde çizgi de kesilir, arası doldurulmaz. Mock modda her katmanın
  bir ivme kanalı var: taban, stage / kat 1 (kat 1 stage'e sabit, tek katman),
  kat 2 ve çatı. Bir renk iki grafikte de aynı katmanı
  gösterir.
- Grafiklerin altındaki kanal adlarının yanında küçük kutular var. Kutuyu kaldırınca o
  kanal grafikten çıkar, veri yine de kaydedilir. Seçim tarayıcıda hatırlanır. Sunum
  modunda (F) kutular gizlenir, sadece seçili kanallar görünür.
- Sağda anlık değerler ve son pencerenin tepe ve RMS değerleri.

Altında "Camera + IMU fusion": menüsünde seçilen katman için aynı yer değiştirmenin üç
çizgisi. Gri kamera, kesikli turuncu tek başına iki kez integrali alınmış IMU, renkli
olan 3D görünümün kullandığı birleşik değer. Altında birleşik değerin ve tek başına
IMU'nun kameradan ne kadar uzak olduğu (RMS) ve birleştirmenin öğrendiği IMU sapması
yazar. Mock sensörler temizken üçü neredeyse çakışır; **realistic sensor errors**
işaretlenince tek başına IMU onlarca milimetre kayar, birleşik çizgi kameranın üstünde
kalır; **roof marker lost** işaretlenince birleşik çatı 1 saniye IMU ile hareket etmeye
devam eder, sonra "veri yok" gösterilir.

Alt kısım, "Stabilizer OFF vs ON" (sadece mock modda):

- Aynı taban hareketi iki kez hesaplanır, biri stabilizör kapalı, biri açık. İki koşu yan
  yana iki 3D model olarak gösterilir (ikisi aynı görüş açısını paylaşır: birini
  sürükleyince ikisi birlikte döner, kaydırma ya da pinch ile zoom, çift tıklama ile
  başa dönüş), altında bir OFF/ON grafiği vardır. Grafik varsayılan olarak çatıyı
  gösterir; başka bir katman (kat 2, stage / kat 1) sağdaki **OFF vs ON details**
  kartından seçilir.
- Büyük yüzde, son birkaç saniyede çatı hareketinin (RMS) ne kadar azaldığını
  gösterir. Yanındaki tablo her kat için OFF ve ON RMS değerlerini son birkaç saniye
  (now) ve bütün koşu (run) için verir; altında stabilizör kapalı ve açıkken
  iletkenlik (transmissibility, çatı ÷ taban) yazar.
- **Reduction over time** grafiği her kat için bir çizgi çizer (çatı düz, kat 2
  kesikli, stage / kat 1 noktalı). Lejanttaki bir ada tıklayınca o çizgi gizlenir ya
  da geri gelir.
- Kesikli **ideal reduction** çizgisi ölçüm değil; kontrolcünün ayarlarından (kazanç
  ve gecikme) formülle hesaplanan değerdir ve yalnızca sinüs girdide çizilir.
  Ayrıntılar kartı bunu sayı olarak gösterir; simülasyon uyuyorsa "✓ data agrees"
  yazar.
- Bu bölüm canlı veriye bağlıdır. Akış durursa veya duraklatılırsa o da durur ve
  başlıkta nedeni yazar.

RMS, sinyalin ortalama büyüklüğüdür. Sinüs için tepe değerin yaklaşık 0,707 katıdır.
Verinin yüzde 60'ından azı varsa RMS hesaplanmaz, "—" görünür.

## Kontroller

- **Space:** açılıştan sonra simülasyonu veya replay'i başlatır, duraklatır ve
  kaldığı yerden devam ettirir. Ayar değiştirince duraklamış bir koşu duraklamış,
  çalışan bir koşu çalışır kalır. Canlı veri duraklatılamaz.
- **R (ya da ↺ düğmesi):** başa sarar. Aynı ayarlarla t = 0'a döner ve yeniden
  Space'i bekler. Canlı veri başa sarılamaz.
- **F:** sunum modu. Sağdaki ayar sütununu gizler.
- **Test input kartı:** dalga şekli, genlik, frekans, kontrolcü kazancı ve gecikmesi.
  Sayıyı yazınca bir saniye içinde kendisi uygulanır. Geçersiz değer reddedilir,
  simülasyon durmaz.
- **Inject a fault kartı:** arıza açılır, kutu işaretli kaldığı sürece devam eder.
  Yedi arıza var: çatı markerının kaybı, kamera referansının kaybı, IMU verisinin
  kesilmesi, IMU'nun doyması, tekrar eden kareler, IMU saatinin eşlenmemesi,
  gerçekçi sensör hataları (IMU sapması ve gürültüsü, kamera gürültüsü).

## Kayıtlar (gerçek veriyle OFF ve ON)

Bir kayıt, aynı sarsıntıyla yapılmış iki koşudan oluşur: biri stabilizatör kapalı (OFF),
biri açık (ON). Kayıtlar `records/` klasöründe, her biri kendi klasöründe durur
(`record_001/off`, `record_001/on`).

- **Create new record** (sağ üst, sadece Live modunda): isim ver ya da boş bırak,
  `record_001`, `record_002` diye gider. OFF koşusunda **● Record**'a bas, sars,
  **■ Stop**'a bas. Stabilizatörü Modül 1'den aç, ON koşusu için aynısını yap. Kötü
  giden koşu yeniden çekilebilir; eskisi silinmez, `_discarded/` içine taşınır.
- OFF/ON sadece bir etikettir. Bu panel motoru açıp kapatmaz. Modül 1 etiketten farklı
  bir durum bildirirse karşılaştırmada uyarı çıkar.
- **Load record** (her modda): kayıtları listeler. OFF ya da ON'u seçince o koşu
  oynatılır. Üstteki şeritte kayıt görünür; OFF ile ON arasında oradan geçilir, ✕ ile
  kapatılır.
- Kayıt yüklüyken "Stabilizer OFF vs ON" bölümü ölçülmüş iki koşuyu gösterir: kat başına
  RMS, azalma yüzdesi ve iki koşunun base girdisi. Sarsıntı aynı değilse (base girdisi
  %25'ten fazla farklıysa) uyarı çıkar.
- `records/example_mock` mock simülasyondan üretildi; diğer modüller bağlanmadan önce
  ekran gösterilebilsin diye var. Her yerde mock olarak işaretli. Yeniden üretmek için:
  `python3 tools/make_example_record.py`.

## Mock modda dalga seçenekleri

- **sine**, **multitone** (aynı anda iki frekans), **chirp** (frekans taraması),
  **noise** (rastgele sarsıntı)
- Üç gerçek deprem kaydı: **İzmit 1999**, **Kahramanmaraş 2023** (Pazarcık
  istasyonu) ve **İstanbul 2025** (Silivri istasyonu). Her biri en büyük yer
  değiştirmesi Amplitude'a eşit olacak şekilde ölçeklenir; baştan oynatmak için R'ye
  basın. Kaynaklar ve işleme yöntemi README'de.

Gerçek bir kayıt aynı genlikteki sinüsten daha yumuşak görünür: en büyük yer
değiştirmesi tek kısa bir atımdır, kaydın çoğu onun epey altındadır.

## Komut satırı örnekleri

```sh
python3 -m app --waveform maras2023 --amplitude 10
python3 -m app --waveform chirp --fault marker-loss --fault imu-dropout
python3 -m app --control off --amplitude 14
python3 -m app --records-root ~/Desktop/kayitlar
python3 -m app --autostart          # Space beklemeden hemen başlat
```

Komut satırındaki dalga adları: `sine`, `multitone`, `chirp`, `noise`, `izmit1999`,
`maras2023`, `istanbul2025`. Doğrulama senaryoları kendi formülle bilinen test sinyallerini
(hareketsiz, sabit, kare, üçgen, testere, basamak, kısa darbe) kullanmaya devam eder;
bunlar mock girdisi olarak sunulmaz.

## Testler

Birim testleri (165 test):

```sh
python3 -m unittest discover -s tests -t .
```

Bağımsız test paketi. 19 senaryoyu ve bir OFF/ON çiftini çalıştırır, her sonucu
önceden bilinen doğru değerle karşılaştırır, sonra rapor yazar:

```sh
python3 tools/run_verification.py
```

Rapor `verification/verification-report.html` dosyasına yazılır. Modülü bağımsız
gösterirken asıl kanıt bu rapor. Senaryolar sıfır hareketten sinüse, kare dalgadan
gürültüye kadar uzanıyor. Doğru cevabı formülle bilinen girdiler kullanıldığı için
sonucun gerçekten doğru olduğu kontrol edilebiliyor.

## Klasör yapısı

```text
app/            uygulamanın kendisi (sunucu, veri hattı, hesaplar, arayüz)
app/adapters/   veri kaynakları: simülasyon, replay, canlı bağlantı, M3 ve M2 okuyucuları
app/data/       üç deprem kaydı
app/web/        tarayıcı arayüzü
contracts/      iç veri formatları (JSON şemaları)
examples/       örnek kayıt dosyaları
test-data/      diğer modüllerin gerçek test çıktıları (Replay'de sunulur)
screenshots/    sunum için panel ekran görüntüleri
records/        OFF/ON kayıtları (git'te sadece mock örnek paylaşılır)
tests/          birim testleri
tools/          test paketi, örnek dosya üretici, eski replay aracı
verification/   son test raporu
EXPECTATIONS.tr.md  M1, M2 ve M3'ten beklentilerimiz ve koordinasyon planı
INTEGRATION.md  diğer modüllerle ilgili varsayımlar ve açık kararlar (İngilizce)
```

## Bilmeniz gerekenler

- Panel motora veya stabilizöre hiçbir komut göndermez, sadece okur.
- Mock modda görünen hiçbir sayı fiziksel ölçüm değildir.
- Eksik veri hiçbir yerde sıfır olarak gösterilmez. Ya boşluk olarak ya da "—" olarak
  görünür.

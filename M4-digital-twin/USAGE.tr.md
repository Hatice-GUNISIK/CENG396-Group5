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

**Live.** Veri gerçekten diğer modüllerden gelir. Şu an sadece M3 (kamera)
okunabiliyor. M1 ve M2 bağlanabiliyor ama formatları belli olmadığı için gelen
kayıtlar yorumlanmadan saklanıyor.

```sh
python3 -m app --live --m3 127.0.0.1:5003
```

**Replay.** Daha önce kaydedilmiş bir dosyayı tekrar oynatır.

```sh
python3 -m app --replay examples/cv_mock.jsonl
python3 -m app --replay examples/normalized_mock.jsonl --speed 0.5
```

## Ekranda neler var

Üst kısım:

- Solda yapının önden görünüşü: masa, taban, stabilizör ve üç kat. Kutular ölçülen
  konuma göre hareket eder. Hareket gözle görülsün diye büyütülmüştür, ölçek başlıkta
  yazar. Verisi olmayan kat kesikli çizilir ve üstünde "NO DATA" yazar.
- Ortada yer değiştirme grafiği (mm) ve ivme grafiği (m/s²). Son 20 saniyeyi gösterir.
  Veri kesilen yerde çizgi de kesilir, arası doldurulmaz. Mock modda her katmanın
  (taban, stage, kat 1-3) bir ivme kanalı var. Bir renk iki grafikte de aynı katmanı
  gösterir.
- Grafiklerin altındaki kanal adlarının yanında küçük kutular var. Kutuyu kaldırınca o
  kanal grafikten çıkar, veri yine de kaydedilir. Seçim tarayıcıda hatırlanır. Sunum
  modunda (F) kutular gizlenir, sadece seçili kanallar görünür.
- Sağda anlık değerler ve son pencerenin tepe ve RMS değerleri.

Alt kısım, "Stabilizer OFF vs ON" (sadece mock modda):

- Aynı taban hareketi iki kez hesaplanır, biri stabilizör kapalı, biri açık. Yan yana
  iki küçük model ve çatı hareketinin grafiği gösterilir.
- Büyük yüzde, son birkaç saniyede çatı hareketinin ne kadar azaldığını gösterir.
  Altındaki tablo aynı hesabı her kat için verir.
- "formula predicts" satırı ölçüm değil, kontrolcünün ayarlarından hesaplanan teorik
  değerdir. Veriyle uyuşuyorsa "data agrees" yazar.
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
  Altı arıza var: çatı markerının kaybı, kamera referansının kaybı, IMU verisinin
  kesilmesi, IMU'nun doyması, tekrar eden kareler, IMU saatinin eşlenmemesi.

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

## Komut satırı örnekleri

```sh
python3 -m app --waveform square --frequency 0.4
python3 -m app --waveform chirp --fault marker-loss --fault imu-dropout
python3 -m app --control off --amplitude 14
python3 -m app --records-root ~/Desktop/kayitlar
python3 -m app --autostart          # Space beklemeden hemen başlat
```

Dalga seçenekleri: zero, constant, sine, square, triangle, sawtooth, multitone, chirp,
step, impulse, noise.

## Testler

Birim testleri (156 test):

```sh
python3 -m unittest discover -s tests -t .
```

Bağımsız test paketi. 18 senaryoyu ve bir OFF/ON çiftini çalıştırır, her sonucu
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
app/adapters/   veri kaynakları: simülasyon, replay, canlı bağlantı, M3 okuyucu
app/web/        tarayıcı arayüzü
contracts/      veri formatları ve M2'ye gönderilen talimat
examples/       örnek kayıt dosyaları
records/        OFF/ON kayıtları (git'te sadece mock örnek paylaşılır)
tests/          birim testleri
tools/          test paketi, örnek dosya üretici, eski replay aracı
verification/   son test raporu
INTEGRATION.md  diğer modüllerle ilgili varsayımlar ve açık kararlar (İngilizce)
```

## Bilmeniz gerekenler

- Panel motora veya stabilizöre hiçbir komut göndermez, sadece okur.
- Mock modda görünen hiçbir sayı fiziksel ölçüm değildir.
- Eksik veri hiçbir yerde sıfır olarak gösterilmez. Ya boşluk olarak ya da "—" olarak
  görünür.

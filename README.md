# 🛒 Market İndirimleri — BİM, A101, ŞOK & Migros Günlük Fırsat Takibi

**BİM, A101, ŞOK ve Migros** marketlerinin günlük indirimli ve aktüel ürünlerini Python ile otomatik olarak toplayan, GitHub Actions ile her gün güncelleyen ve harici framework gerektirmeyen tek sayfalık, mobil uyumlu bir web arayüzünde listeleyen eksiksiz proje.

---

## 📁 Proje Dosya Yapısı

```text
.
├── scraper.py                         # BİM, A101, ŞOK, Migros veri toplayıcı
├── products.json                      # Otomatik üretilen güncel ürün veritabanı
├── index.html                         # Tek dosya, mobil uyumlu web arayüzü (HTML+CSS+JS)
├── requirements.txt                   # Python kütüphaneleri
├── README.md                          # Kurulum ve yayınlama rehberi
└── .github/
    └── workflows/
        └── daily_scrape.yml           # Her sabah 08:00 (TR) çalışan GitHub Actions iş akışı
```

---

## ✨ Özellikler

- **Bağımsız Market Tarayıcıları (`scraper.py`)**: BİM, A101, ŞOK ve Migros birbirinden bağımsız fonksiyonlarda çalışır. Herhangi bir marketin sitesi hata verirse veya bot koruması uygularsa uyarı logu yazılır ve diğer marketler sorunsuz şekilde toplanmaya devam eder.
- **Standart JSON Şeması (`products.json`)**: Son güncelleme zamanı (Türkiye saati `GG.AA.YYYY SS:DD`), toplam ürün sayısı ve her ürün için `id`, `market`, `name`, `category`, `price`, `old_price`, `image`, `url` alanları tutulur.
- **Modern & Mobil Uyumlu Arayüz (`index.html`)**:
  - Marka renklerine özel filtre sekmeleri (**BİM** kırmızı, **A101** turkuaz, **ŞOK** sarı/lacivert, **Migros** turuncu) ve resmi aktüel sayfalarına tek tıkla geçiş.
  - Türkçe harf duyarlı anlık arama, kategori filtresi, "Sadece İndirimli" seçeneği ve indirim oranı / tasarruf / fiyat sıralaması.
  - Eski fiyatı bulunan ürünlerde otomatik **indirim yüzdesi rozeti (`-%XX`)** ve **TL tasarruf etiketi**.
  - **Alışveriş Listem**: `localStorage` ile tarayıcıda kalıcı olarak saklanır; adet artırma/azaltma, toplam tutar, toplam tasarruf, market bazlı özet ve tek tıkla panoya kopyalama sunar.
  - iPhone SE gibi küçük ekranlı telefonlarda taşma yapmadan rahat kullanım için tam duyarlı (responsive) tasarım.
- **Önbellek Korumalı Veri Yükleme**: `index.html`, `products.json?t=<timestamp>` şeklinde istek atarak her açılışta en güncel veriyi çeker.

---

## 💻 Yerelde Kurulum ve Test

### 1. Gereksinimler
- Python **3.10+** (önerilen 3.12 veya 3.13)

### 2. Bağımlılıkları Yükleyin
Proje klasöründe terminal (PowerShell veya Bash) açın:

```bash
# (İsteğe bağlı) Sanal ortam oluşturun
python -m venv .venv

# Windows (PowerShell):
.venv\Scripts\Activate.ps1
# macOS / Linux:
# source .venv/bin/activate

# Paketleri kurun
pip install -r requirements.txt
```

### 3. Verileri Toplayın (`products.json` oluşturma)
```bash
python scraper.py
```
Komut tamamlandığında proje dizininde güncel `products.json` dosyası oluşur ve terminalde her marketten kaç ürün çekildiği özetlenir.

> **Not (Bot Koruması Hakkında):** Bazı market siteleri (ör. A101) zaman zaman Cloudflare bot koruması (`HTTP 403`) uygulayabilmektedir. Böyle bir durumda `scraper.py` hata logu yazar ancak programı çökertmeden diğer marketlerin verilerini kaydetmeye devam eder. Arayüzdeki **Resmi Aktüel & Fırsat Sayfaları** butonlarından ilgili marketin sayfasına doğrudan ulaşabilirsiniz.

### 4. Web Arayüzünü Yerelde Görüntüleyin
Tarayıcılar güvenlik (CORS) nedeniyle `index.html` dosyasını doğrudan `file://` olarak açtığınızda `fetch('./products.json')` isteğini engelleyebilir. Yerel bir HTTP sunucusu başlatın:

```bash
python -m http.server 8000
```
Ardından tarayıcınızda şu adresi açın:
- **http://localhost:8000**

---

## 🚀 GitHub Pages ve GitHub Actions Kurulumu (Ücretsiz Otomatik Yayın)

Bu projeyi GitHub'a yüklediğinizde hem ücretsiz olarak yayınlayabilir (GitHub Pages) hem de her sabah Türkiye saatiyle **08:00'de** otomatik güncellenmesini (GitHub Actions) sağlayabilirsiniz.

### Adım 1: Projeyi GitHub'a Yükleyin
1. GitHub'da yeni bir **Public** (veya GitHub Pro ile Private) depo (repository) oluşturun (ör. `market-indirimleri`).
2. Proje klasöründe aşağıdaki komutları çalıştırın:

```bash
git init
git add .
git commit -m "feat: market indirimleri projesi oluşturuldu"
git branch -M main
git remote add origin https://github.com/<KULLANICI_ADINIZ>/market-indirimleri.git
git push -u origin main
```

### Adım 2: GitHub Actions Yazma İznini Açın (`Read and write permissions`)
Otomatik tarayıcının güncellenen `products.json` dosyasını depoya `commit` ve `push` edebilmesi için bu ayar şarttır:

1. GitHub deponuzun üst menüsünden **Settings** (Ayarlar) sekmesine tıklayın.
2. Sol menüden **Actions** -> **General** yolunu izleyin.
3. Sayfanın en altındaki **Workflow permissions** bölümüne inin.
4. **Read and write permissions** seçeneğini işaretleyin.
5. **Save** (Kaydet) butonuna tıklayın.

### Adım 3: GitHub Pages'i Aktifleştirin
1. Yine **Settings** (Ayarlar) sekmesindeyken sol menüden **Pages** bölümüne tıklayın.
2. **Build and deployment** -> **Source** kısmında **Deploy from a branch** seçili olsun.
3. **Branch** olarak **`main`** ve klasör olarak **`/ (root)`** seçip **Save** butonuna tıklayın.
4. 1-2 dakika içinde siteniz şu adreste yayına girecektir:
   `https://<KULLANICI_ADINIZ>.github.io/market-indirimleri/`

### Adım 4: İş Akışını Manuel Test Edin
1. Deponuzda üst menüden **Actions** sekmesine tıklayın.
2. Sol listeden **Günlük Market İndirimlerini Çek** iş akışını seçin.
3. Sağ üstteki **Run workflow** -> **Run workflow** butonuna tıklayarak ilk güncellemeyi hemen tetikleyin.
4. İşlem yeşil onay (✅) aldığında `products.json` otomatik olarak güncellenir ve web siteniz yeni verileri gösterir.

---

## 🧾 `products.json` Veri Şeması

```json
{
  "updated_at": "01.12.2026 08:00",
  "count": 350,
  "products": [
    {
      "id": "migros-20000004110062",
      "market": "Migros",
      "name": "Komili Ayçiçek Yağı 5 L",
      "category": "Temel Gıda",
      "price": 499.95,
      "old_price": 586.95,
      "image": "https://images.migrosone.com/...",
      "url": "https://www.migros.com.tr/..."
    }
  ]
}
```

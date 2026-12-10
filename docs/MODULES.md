# Modul yang sudah diimplementasikan (cabang `dev`)

Dokumen ini mencatat apa yang sudah menjadi kode paket di luar lapisan konfigurasi (M0), dari mana logikanya berasal,
dan apa yang **belum** ada. Semua tes memakai data sintetis; tidak ada data XN2006 atau data pihak ketiga yang disalin.

## Status

| Modul | Berkas | Isi | Asal di XN2006 v1.1.5 | Status |
|---|---|---|---|---|
| M0 | `seisnexus/config.py` | muat, validasi, hash konfigurasi | `00_setup_config.py` | ada (0.0.1) |
| M1 | `seisnexus/inventory.py` | inventaris berkas waveform, tabel kanal/stasiun, katalog referensi, jendela uji dan kontrol | `01_inventory_catalog.py`, sel 8, 9, 13, 15 | ada; silang-cek StationXML dan manifest unduhan belum |
| QC | `seisnexus/picks.py` | stasiun dikecualikan, ambang probabilitas per stasiun, koreksi waktu per fasa (drop/shift), celah azimut, kontrol shuffle | `06` (`clock_fix`), `03` (`filter_station_picks`, `shuffle_station_times`), `02` (`az_gap`) | ada |
| M5 | `seisnexus/catalog.py` | pencocokan ke katalog, tier A/B/C, konsensus lintas model, tabel asosiasi palsu | `02` (`match`, `tier`), `03` (`build_consensus`, `tier_consensus`, `grid_counts`) | ada |
| uji | `seisnexus/dummy.py` | data sintetis (tabel kanal, katalog, pohon berkas, tabel event per model, pick) | tidak ada (skema meniru XN2006) | ada |
| M2 picking | - | PhaseNet/EQTransformer lewat SeisBench | `02` | belum |
| M3 asosiasi | - | PyOcto + model kecepatan 1-D | `02` | belum |
| M4a kalibrasi delay | - | estimasi delay stasiun | `03` | belum |
| M6-M10 | - | blind review, run penuh + freeze id, relokasi, magnitudo, analisis | `05` - `09` | belum |

## Kesamaan dengan skrip asli

Fungsi `match_events`, `tier_event`, `build_consensus`, `tier_consensus`, `false_association_grid`, `az_gap`,
`apply_time_corrections` (versi fasa-sadar dari `clock_fix` di `06`) dan `shuffle_station_times` diuji **identik**
terhadap fungsi aslinya (diambil langsung dari skrip XN2006 dengan `ast`, bukan disalin ulang) pada data sintetis:
tabel hasil sama persis (`assert_frame_equal`), termasuk benih acak `1000 + n` untuk shuffle. Pembandingan ini
dilakukan sekali secara manual; tes otomatis di `tests/` memeriksa sifat-sifat fungsi, bukan kesamaan dengan skrip asli.

Ini belum membuktikan bahwa katalog rilis XN2006 (freeze id `eeb18452`) dapat direproduksi: itu butuh tahap picking,
asosiasi dan delay (M2-M4a) yang belum dipindahkan.

## Perbedaan yang disengaja

- Ambang dan aturan dibaca dari konfigurasi (`tiers`, `consensus`, `station_qc`, `shuffle`), bukan dari kamus global.
- Fungsi M1 tidak memakai ObsPy atau pyproj dan tidak mencetak apa pun; masalah data memunculkan `ValueError`
  (XN2006 memakai `assert`).
- `build_consensus` mengurutkan nama model sebelum mengulang (agar deterministik). Hasilnya tidak berubah, karena
  tiap model memilih kandidatnya sendiri dalam satu klaster.
- Waktu aturan koreksi dibaca sebagai UTC bila tidak menyebut zona waktu (`UTCDateTime` di XN2006 juga UTC).

## Menjalankan

```
pip install -e .[test]
pytest
python examples/yogya2006_dummy/run_demo.py
```

Demo membuat proyek sintetis di folder sementara lalu menjalankan M1, konsensus M5, aturan QC stasiun dan kontrol
shuffle. Event per model di demo **disimulasikan**; tidak ada picking atau asosiasi yang dijalankan.

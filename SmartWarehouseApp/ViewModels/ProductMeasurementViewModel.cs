using System;
using System.Collections.ObjectModel;
using System.Threading.Tasks;
using System.Windows.Input;
using SmartWarehouse.Client.Models;
using SmartWarehouse.Client.Services;
using SmartWarehouse.Client.Views;

namespace SmartWarehouse.Client.ViewModels;

/// <summary>
/// Modül 1: Ürün Tanımlama ve 5x5 cm ArUco Çift Açılı Hacim Ölçümü.
/// P2-5: Demo sabit değerler kaldırıldı; tüm alanlar boş başlar.
/// P0-6: Tüm kamera/dosya/ağ çağrıları try/catch ve SafeAsyncRelayCommand içinde.
/// </summary>
public class ProductMeasurementViewModel : BaseViewModel
{
    private readonly IWarehouseApiService _apiService;
    private CapturedImageResult? _topImage;
    private CapturedImageResult? _sideImage;
    private CameraCaptureStage _captureStage = CameraCaptureStage.TopDownView;

    private string _productCode = string.Empty;
    private string _productName = string.Empty;
    private string _ean13 = string.Empty;
    private decimal _width;
    private decimal _length;
    private decimal _height;
    private decimal _volumeCm3;
    private decimal? _weightKg;
    private bool _isWeightConstraintActive = true;
    private string _packingRecommendationSummary = string.Empty;
    private string _measurementConfidenceText = string.Empty;

    public ProductMeasurementViewModel(IWarehouseApiService apiService, IFileLoggerService logger) : base(logger)
    {
        _apiService = apiService;
        CaptureTopCameraCommand = new SafeAsyncRelayCommand(() => LoadImageAsync(isTop: true, useCamera: true), ex => HandleCommandError(ex, "Üst görsel hatası"));
        PickTopFileCommand = new SafeAsyncRelayCommand(() => LoadImageAsync(isTop: true, useCamera: false), ex => HandleCommandError(ex, "Üst dosya hatası"));
        CaptureSideCameraCommand = new SafeAsyncRelayCommand(() => LoadImageAsync(isTop: false, useCamera: true), ex => HandleCommandError(ex, "Yan görsel hatası"));
        PickSideFileCommand = new SafeAsyncRelayCommand(() => LoadImageAsync(isTop: false, useCamera: false), ex => HandleCommandError(ex, "Yan dosya hatası"));
        ScanBarcodeViaCameraCommand = new SafeAsyncRelayCommand(ScanBarcodeViaCameraAsync, ex => HandleCommandError(ex, "Barkod tarama hatası"));
        AnalyzeDualImagesCommand = new SafeAsyncRelayCommand(AnalyzeDualImagesAsync, ex => HandleCommandError(ex, "Ölçüm çözümleme hatası"));
        SaveProductCommand = new SafeAsyncRelayCommand(SaveProductAsync, ex => HandleCommandError(ex, "Ürün kayıt hatası"));
    }

    public ObservableCollection<BinPackingRecommendationItemDto> PackingRecommendations { get; } = new();

    public CameraCaptureStage CaptureStage { get => _captureStage; set => SetProperty(ref _captureStage, value); }
    public string ProductCode { get => _productCode; set => SetProperty(ref _productCode, value); }
    public string ProductName { get => _productName; set => SetProperty(ref _productName, value); }
    public string Ean13 { get => _ean13; set => SetProperty(ref _ean13, value); }
    public decimal Width { get => _width; set { if (SetProperty(ref _width, value)) RecalculateVolume(); } }
    public decimal Length { get => _length; set { if (SetProperty(ref _length, value)) RecalculateVolume(); } }
    public decimal Height { get => _height; set { if (SetProperty(ref _height, value)) RecalculateVolume(); } }
    public decimal VolumeCm3 { get => _volumeCm3; set => SetProperty(ref _volumeCm3, value); }
    public decimal? WeightKg { get => _weightKg; set => SetProperty(ref _weightKg, value); }
    public bool IsWeightConstraintActive { get => _isWeightConstraintActive; set => SetProperty(ref _isWeightConstraintActive, value); }
    public string PackingRecommendationSummary { get => _packingRecommendationSummary; set => SetProperty(ref _packingRecommendationSummary, value); }
    public string MeasurementConfidenceText { get => _measurementConfidenceText; set => SetProperty(ref _measurementConfidenceText, value); }

    public ICommand CaptureTopCameraCommand { get; }
    public ICommand PickTopFileCommand { get; }
    public ICommand CaptureSideCameraCommand { get; }
    public ICommand PickSideFileCommand { get; }
    public ICommand ScanBarcodeViaCameraCommand { get; }
    public ICommand AnalyzeDualImagesCommand { get; }
    public ICommand SaveProductCommand { get; }

    public void SetCapturedImage(bool isTop, CapturedImageResult img)
    {
        if (isTop)
        {
            _topImage = img;
            CaptureStage = CameraCaptureStage.SideProfileView;
            StatusMessage = "Aşama 1 (Üst görsel) hazır. Şimdi Aşama 2 (Yan profil) görselini çekin veya seçin.";
        }
        else
        {
            _sideImage = img;
            StatusMessage = "Aşama 2 (Yan görsel) hazır. '5x5 ArUco ile Boyutları Çözümle' butonuna basabilirsiniz.";
        }
    }

    private void RecalculateVolume() => VolumeCm3 = Math.Round(Width * Length * Height, 2);

    private async Task LoadImageAsync(bool isTop, bool useCamera)
    {
        CaptureStage = isTop ? CameraCaptureStage.TopDownView : CameraCaptureStage.SideProfileView;
        var title = isTop
            ? "Aşama 1: 5x5 cm ArUco (Ürün Üst Yüzeyinde) Üst Görsel"
            : "Aşama 2: 5x5 cm ArUco (Zemin Hizalı) Yan Görsel";

        var result = useCamera
            ? await CameraMediaHelper.CaptureFromCameraAsync(title, Logger)
            : await CameraMediaHelper.PickFromFileAsync(title, Logger);

        if (!result.IsSuccess)
        {
            StatusMessage = result.ErrorMessage ?? "Görsel alınamadı.";
            return;
        }
        SetCapturedImage(isTop, result);
    }

    private async Task ScanBarcodeViaCameraAsync()
    {
        var result = await CameraMediaHelper.CaptureFromCameraAsync("Ürün EAN-13 Barkodunu Kameraya Okutun", Logger);
        if (!result.IsSuccess)
        {
            StatusMessage = result.ErrorMessage ?? "Barkod fotoğrafı alınamadı.";
            return;
        }

        try
        {
            IsBusy = true;
            StatusMessage = "Sunucu yedek çözücüsü ile barkod okunuyor...";
            var scan = await _apiService.ScanCodeFromImageAsync(result);
            if (!string.IsNullOrWhiteSpace(scan.DetectedCode))
            {
                Ean13 = scan.DetectedCode;
                StatusMessage = $"Barkod Okundu: {Ean13} ({scan.CodeType} / {scan.DecoderUsed})";
            }
        }
        finally
        {
            IsBusy = false;
        }
    }

    private async Task AnalyzeDualImagesAsync()
    {
        if (_topImage == null || _sideImage == null)
        {
            StatusMessage = "Lütfen önce hem 1. Aşama (Üst) hem de 2. Aşama (Yan) görselini çekiniz veya seçiniz.";
            return;
        }

        try
        {
            IsBusy = true;
            StatusMessage = "5x5 cm ArUco homografi rektifikasyonu ve boyut analizi yapılıyor...";
            var result = await _apiService.MeasureDualAngleAsync(_topImage, _sideImage);

            Width = result.Width;
            Length = result.Length;
            Height = result.Height;
            VolumeCm3 = result.VolumeCm3;
            if (!string.IsNullOrWhiteSpace(result.DetectedBarcode))
                Ean13 = result.DetectedBarcode;

            var warnSuffix = result.Warnings.Count > 0 ? $" | Uyarılar: {string.Join(" ; ", result.Warnings)}" : "";
            MeasurementConfidenceText = $"Güven: %{Math.Round(result.Confidence * 100, 0)} | Marker ID: {result.MarkerId} ({result.MarkerSizeMm} mm){warnSuffix}";
            StatusMessage = $"Ölçüm Başarılı: {Width} × {Length} × {Height} cm ({VolumeCm3} cm³)";
        }
        finally
        {
            IsBusy = false;
        }
    }

    private async Task SaveProductAsync()
    {
        if (string.IsNullOrWhiteSpace(ProductCode) || string.IsNullOrWhiteSpace(ProductName))
        {
            StatusMessage = "Ürün Kodu ve Ürün Adı zorunludur.";
            return;
        }
        if (Width <= 0 || Length <= 0 || Height <= 0)
        {
            StatusMessage = "Genişlik, Uzunluk ve Yükseklik sıfırdan büyük olmalıdır.";
            return;
        }

        try
        {
            IsBusy = true;
            var response = await _apiService.CreateProductAsync(new ProductCreateRequestDto
            {
                ProductCode = ProductCode.Trim(),
                ProductName = ProductName.Trim(),
                Ean13 = string.IsNullOrWhiteSpace(Ean13) ? null : Ean13.Trim(),
                Width = Width,
                Length = Length,
                Height = Height,
                Weight = WeightKg,
                IsWeightConstraintActive = IsWeightConstraintActive
            });

            Ean13 = response.Product.Ean13;
            PackingRecommendationSummary = response.BinPackingSimulation.SummaryText;
            PackingRecommendations.Clear();
            foreach (var rec in response.BinPackingSimulation.Recommendations)
                PackingRecommendations.Add(rec);

            StatusMessage = $"Ürün kaydedildi (EAN-13: {Ean13}). {PackingRecommendationSummary}";
        }
        finally
        {
            IsBusy = false;
        }
    }
}

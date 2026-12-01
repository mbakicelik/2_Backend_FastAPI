using System;
using System.Collections.ObjectModel;
using System.IO;
using System.Threading.Tasks;
using System.Windows.Input;
using Microsoft.Maui.Controls;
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

    private ImageSource? _topImagePreview;
    private ImageSource? _sideImagePreview;
    private ImageSource? _topVerifiedPreview;
    private ImageSource? _sideVerifiedPreview;
    private string _topCaptureBadge = "Bekleniyor";
    private string _sideCaptureBadge = "Bekleniyor";

    // Etkileşimli kutu düzeltme için son analiz verileri
    public byte[]? LastTopRectifiedBytes { get; private set; }
    public byte[]? LastSideRectifiedBytes { get; private set; }
    public int LastTopRectifiedWidthPx { get; private set; }
    public int LastTopRectifiedHeightPx { get; private set; }
    public int LastSideRectifiedWidthPx { get; private set; }
    public int LastSideRectifiedHeightPx { get; private set; }
    public double LastPpmTop { get; private set; }
    public double LastPpmSide { get; private set; }
    public double[] LastTopBoxNorm { get; private set; } = { 0.25, 0.20, 0.75, 0.80 };
    public double[] LastSideBoxNorm { get; private set; } = { 0.25, 0.20, 0.75, 0.80 };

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
    public decimal VolumeCm3
    {
        get => _volumeCm3;
        set
        {
            if (SetProperty(ref _volumeCm3, value))
                OnPropertyChanged(nameof(VolumeDisplayText));
        }
    }
    public string VolumeDisplayText => VolumeCm3 > 0 ? $"{VolumeCm3:N1} cm³" : "— cm³";

    public decimal? WeightKg { get => _weightKg; set => SetProperty(ref _weightKg, value); }
    public bool IsWeightConstraintActive { get => _isWeightConstraintActive; set => SetProperty(ref _isWeightConstraintActive, value); }
    public string PackingRecommendationSummary { get => _packingRecommendationSummary; set => SetProperty(ref _packingRecommendationSummary, value); }

    public string MeasurementConfidenceText
    {
        get => _measurementConfidenceText;
        set
        {
            if (SetProperty(ref _measurementConfidenceText, value))
                OnPropertyChanged(nameof(HasConfidenceText));
        }
    }
    public bool HasConfidenceText => !string.IsNullOrWhiteSpace(MeasurementConfidenceText);

    public ImageSource? TopImagePreview { get => _topImagePreview; set => SetProperty(ref _topImagePreview, value); }
    public ImageSource? SideImagePreview { get => _sideImagePreview; set => SetProperty(ref _sideImagePreview, value); }
    public string TopCaptureBadge { get => _topCaptureBadge; set => SetProperty(ref _topCaptureBadge, value); }
    public string SideCaptureBadge { get => _sideCaptureBadge; set => SetProperty(ref _sideCaptureBadge, value); }

    public ImageSource? TopVerifiedPreview
    {
        get => _topVerifiedPreview;
        set
        {
            if (SetProperty(ref _topVerifiedPreview, value))
                OnPropertyChanged(nameof(HasVerifiedPreviews));
        }
    }

    public ImageSource? SideVerifiedPreview
    {
        get => _sideVerifiedPreview;
        set
        {
            if (SetProperty(ref _sideVerifiedPreview, value))
                OnPropertyChanged(nameof(HasVerifiedPreviews));
        }
    }

    public bool HasVerifiedPreviews => TopVerifiedPreview != null || SideVerifiedPreview != null;

    public ICommand CaptureTopCameraCommand { get; }
    public ICommand PickTopFileCommand { get; }
    public ICommand CaptureSideCameraCommand { get; }
    public ICommand PickSideFileCommand { get; }
    public ICommand ScanBarcodeViaCameraCommand { get; }
    public ICommand AnalyzeDualImagesCommand { get; }
    public ICommand SaveProductCommand { get; }

    public void SetCapturedImage(bool isTop, CapturedImageResult img)
    {
        var copy = (byte[])img.Bytes.Clone();
        var src = ImageSource.FromStream(() => new MemoryStream(copy));
        if (isTop)
        {
            _topImage = img;
            TopImagePreview = src;
            TopCaptureBadge = "Hazır ✓";
            CaptureStage = CameraCaptureStage.SideProfileView;
            StatusMessage = "Üst görsel hazır. Şimdi yan profil görselini çekin veya galeriden seçin.";
        }
        else
        {
            _sideImage = img;
            SideImagePreview = src;
            SideCaptureBadge = "Hazır ✓";
            StatusMessage = "Üst ve yan görseller hazır. 'Boyutları Hesapla' butonuna basabilirsiniz.";
        }
    }

    private void RecalculateVolume() => VolumeCm3 = Math.Round(Width * Length * Height, 2);

    private static ImageSource? DecodeBase64Image(string? base64)
    {
        if (string.IsNullOrWhiteSpace(base64)) return null;
        try
        {
            var bytes = Convert.FromBase64String(base64);
            return ImageSource.FromStream(() => new MemoryStream(bytes));
        }
        catch
        {
            return null;
        }
    }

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
        var result = await CameraMediaHelper.PickFromFileAsync("EAN-13 Barkod Görseli Seçin", Logger);
        if (!result.IsSuccess)
        {
            StatusMessage = result.ErrorMessage ?? "Barkod görseli seçilemedi.";
            return;
        }
        await ScanBarcodeFromImageAsync(result);
    }

    public async Task ScanBarcodeFromImageAsync(CapturedImageResult result)
    {
        try
        {
            IsBusy = true;
            StatusMessage = "Sunucu çözücüsü ile barkod okunuyor...";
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
            StatusMessage = "Lütfen önce hem Üst hem de Yan görselini çekiniz veya seçiniz.";
            return;
        }

        try
        {
            IsBusy = true;
            StatusMessage = "5x5 cm ArUco homografi ve ürün kontur analizi yapılıyor...";
            var result = await _apiService.MeasureDualAngleAsync(_topImage, _sideImage);

            Width = result.Width;
            Length = result.Length;
            Height = result.Height;
            VolumeCm3 = result.VolumeCm3;
            if (!string.IsNullOrWhiteSpace(result.DetectedBarcode))
                Ean13 = result.DetectedBarcode;

            TopVerifiedPreview = DecodeBase64Image(result.TopPreviewBase64);
            SideVerifiedPreview = DecodeBase64Image(result.SidePreviewBase64);

            LastTopRectifiedBytes = TryDecodeBase64Bytes(result.TopRectifiedBase64);
            LastSideRectifiedBytes = TryDecodeBase64Bytes(result.SideRectifiedBase64);
            LastTopRectifiedWidthPx = result.TopRectifiedWidthPx ?? 0;
            LastTopRectifiedHeightPx = result.TopRectifiedHeightPx ?? 0;
            LastSideRectifiedWidthPx = result.SideRectifiedWidthPx ?? 0;
            LastSideRectifiedHeightPx = result.SideRectifiedHeightPx ?? 0;
            LastPpmTop = (double)result.PpmTop;
            LastPpmSide = (double)result.PpmSide;
            if (result.TopBoxNorm is { Count: >= 4 })
                LastTopBoxNorm = new[] { result.TopBoxNorm[0], result.TopBoxNorm[1], result.TopBoxNorm[2], result.TopBoxNorm[3] };
            if (result.SideBoxNorm is { Count: >= 4 })
                LastSideBoxNorm = new[] { result.SideBoxNorm[0], result.SideBoxNorm[1], result.SideBoxNorm[2], result.SideBoxNorm[3] };

            var warnSuffix = result.Warnings.Count > 0 ? $"\nUyarı: {string.Join(" • ", result.Warnings)}" : "";
            MeasurementConfidenceText = $"Güven: %{Math.Round(result.Confidence * 100, 0)}  •  ArUco #{result.MarkerId} ({result.MarkerSizeMm:0} mm){warnSuffix}";
            StatusMessage = $"Ölçüm tamamlandı: {Width} × {Length} × {Height} cm ({VolumeCm3:N1} cm³)";
        }
        finally
        {
            IsBusy = false;
        }
    }

    public void ApplyManualBoxAdjustment(bool isTopView, AdjustedBoxResult adj)
    {
        if (isTopView)
        {
            LastTopBoxNorm = new[] { adj.X0, adj.Y0, adj.X1, adj.Y1 };
            Width = adj.PrimaryCm;
            Length = adj.SecondaryCm;
            StatusMessage = $"Üst kutu güncellendi: {Width} × {Length} × {Height} cm ({VolumeCm3:N1} cm³)";
        }
        else
        {
            LastSideBoxNorm = new[] { adj.X0, adj.Y0, adj.X1, adj.Y1 };
            Height = adj.PrimaryCm;
            StatusMessage = $"Yan kutu güncellendi: {Width} × {Length} × {Height} cm ({VolumeCm3:N1} cm³)";
        }
    }

    private static byte[]? TryDecodeBase64Bytes(string? base64)
    {
        if (string.IsNullOrWhiteSpace(base64)) return null;
        try { return Convert.FromBase64String(base64); }
        catch { return null; }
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

using System;
using System.Collections.Generic;
using System.Collections.ObjectModel;
using System.Globalization;
using System.IO;
using System.Linq;
using System.Security.Cryptography;
using System.Text;
using System.Text.RegularExpressions;
using System.Threading.Tasks;
using System.Windows.Input;
using Microsoft.Maui.Controls;
using SmartWarehouse.Client.Models;
using SmartWarehouse.Client.Services;
using SmartWarehouse.Client.Views;

namespace SmartWarehouse.Client.ViewModels;

/// <summary>
/// Modül 1: Ürün Tanımlama ve 5x5 cm ArUco Çift Açılı Hacim Ölçümü.
/// Etiket barkod/QR bilgisinden veya ürün adından otomatik ürün kodu üretimi destekler.
/// </summary>
public class ProductMeasurementViewModel : BaseViewModel
{
    private enum ProductCodeOrigin
    {
        None,
        AutoFromName,
        AutoFromLabel,
        Manual
    }

    private readonly IWarehouseApiService _apiService;
    private CapturedImageResult? _topImage;
    private CapturedImageResult? _sideImage;
    private CameraCaptureStage _captureStage = CameraCaptureStage.TopDownView;

    private string _productCode = string.Empty;
    private string _productName = string.Empty;
    private string _ean13 = string.Empty;
    private ProductCodeOrigin _productCodeOrigin = ProductCodeOrigin.None;
    private bool _isProgrammaticCodeChange;
    private string _productCodeHintText = "Etiketten okunur; etiket yoksa ürün adından otomatik üretilir.";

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
    public double[] LastTopQuadNorm { get; private set; } = { 0.25, 0.20, 0.75, 0.20, 0.75, 0.80, 0.25, 0.80 };
    public double[] LastSideQuadNorm { get; private set; } = { 0.25, 0.20, 0.75, 0.20, 0.75, 0.80, 0.25, 0.80 };
    public List<double[]> LastTopAltQuadsNorm { get; private set; } = new();
    public List<double[]> LastSideAltQuadsNorm { get; private set; } = new();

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
        RegenerateProductCodeCommand = new Command(RegenerateProductCode);
    }

    public ObservableCollection<BinPackingRecommendationItemDto> PackingRecommendations { get; } = new();

    public CameraCaptureStage CaptureStage { get => _captureStage; set => SetProperty(ref _captureStage, value); }

    public string ProductCode
    {
        get => _productCode;
        set
        {
            var next = value ?? string.Empty;
            if (SetProperty(ref _productCode, next) && !_isProgrammaticCodeChange)
            {
                if (string.IsNullOrWhiteSpace(next))
                {
                    _productCodeOrigin = ProductCodeOrigin.None;
                    ProductCodeHintText = "Etiketten okunur; etiket yoksa ürün adından otomatik üretilir.";
                }
                else
                {
                    _productCodeOrigin = ProductCodeOrigin.Manual;
                    ProductCodeHintText = "Ürün kodu elle düzenlendi.";
                }
            }
        }
    }

    public string ProductCodeHintText
    {
        get => _productCodeHintText;
        private set => SetProperty(ref _productCodeHintText, value);
    }

    public string ProductName
    {
        get => _productName;
        set
        {
            var next = value ?? string.Empty;
            if (SetProperty(ref _productName, next))
            {
                TryAutoGenerateCodeFromName();
            }
        }
    }

    public string Ean13
    {
        get => _ean13;
        set
        {
            var next = (value ?? string.Empty).Trim();
            if (SetProperty(ref _ean13, next))
            {
                // Elle geçerli ticari EAN-13 girildiyse ve henüz özel ürün kodu yoksa etiketten doldur
                if (IsValidEan13(next) && !next.StartsWith("200", StringComparison.Ordinal) &&
                    (_productCodeOrigin == ProductCodeOrigin.None || _productCodeOrigin == ProductCodeOrigin.AutoFromName))
                {
                    SetProductCodeProgrammatically(next, ProductCodeOrigin.AutoFromLabel, "Etiketteki EAN-13 kodundan otomatik dolduruldu.");
                }
            }
        }
    }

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
    public ICommand RegenerateProductCodeCommand { get; }

    private void SetProductCodeProgrammatically(string code, ProductCodeOrigin origin, string hint)
    {
        _isProgrammaticCodeChange = true;
        try
        {
            _productCodeOrigin = origin;
            ProductCode = code;
            ProductCodeHintText = hint;
        }
        finally
        {
            _isProgrammaticCodeChange = false;
        }
    }

    private void TryAutoGenerateCodeFromName()
    {
        if (_productCodeOrigin != ProductCodeOrigin.None && _productCodeOrigin != ProductCodeOrigin.AutoFromName)
            return;

        if (string.IsNullOrWhiteSpace(ProductName))
        {
            SetProductCodeProgrammatically(string.Empty, ProductCodeOrigin.None,
                "Etiketten okunur; etiket yoksa ürün adından otomatik üretilir.");
            return;
        }

        var generated = GenerateProductCodeFromName(ProductName);
        SetProductCodeProgrammatically(generated, ProductCodeOrigin.AutoFromName,
            "Etikette kod olmadığı için ürün adından otomatik üretildi.");
    }

    private void RegenerateProductCode()
    {
        var cleanEan = (Ean13 ?? string.Empty).Trim();
        // Etiketten gelen bir EAN-13 varsa ve şu an ürün kodu o değilse önce etiket kodunu öner,
        // zaten etiket koduysa veya etiket yoksa ürün adından anlamlı kod üret.
        if (!string.IsNullOrWhiteSpace(ProductName))
        {
            if (IsValidEan13(cleanEan) && !cleanEan.StartsWith("200", StringComparison.Ordinal) &&
                !string.Equals(ProductCode, cleanEan, StringComparison.OrdinalIgnoreCase) &&
                _productCodeOrigin == ProductCodeOrigin.None)
            {
                SetProductCodeProgrammatically(cleanEan, ProductCodeOrigin.AutoFromLabel,
                    "Etiketteki EAN-13 barkodundan alındı.");
            }
            else
            {
                var generated = GenerateProductCodeFromName(ProductName);
                SetProductCodeProgrammatically(generated, ProductCodeOrigin.AutoFromName,
                    "Ürün adından otomatik üretildi.");
            }
            StatusMessage = $"Ürün kodu güncellendi: {ProductCode}";
        }
        else if (IsValidEan13(cleanEan))
        {
            SetProductCodeProgrammatically(cleanEan, ProductCodeOrigin.AutoFromLabel,
                "Etiketteki EAN-13 barkodundan alındı.");
            StatusMessage = $"Ürün kodu barkoddan dolduruldu: {ProductCode}";
        }
        else
        {
            StatusMessage = "Otomatik kod üretmek için önce Ürün Adı girin veya etiket/barkod tarayın.";
        }
    }

    /// <summary>
    /// Canlı tarayıcıdan, galeriden veya ölçüm görsellerinden okunan barkod/QR/etiket kodunu işler.
    /// - Geçerli EAN-13 ise hem EAN-13 hem de (elle düzenlenmemişse) Ürün Kodu alanını doldurur.
    /// - Yapılandırılmış QR/etiket (CODE:..., KOD=..., NAME:...) veya Code-128/39 SKU ise Ürün Kodu (+ varsa Ürün Adı) doldurur.
    /// </summary>
    public void ApplyScannedLabelCode(string rawCode, string? sourceLabel = null)
    {
        var trimmed = (rawCode ?? string.Empty).Trim();
        if (string.IsNullOrEmpty(trimmed)) return;

        if (IsValidEan13(trimmed))
        {
            _isProgrammaticCodeChange = true;
            try
            {
                SetProperty(ref _ean13, trimmed, nameof(Ean13));
            }
            finally
            {
                _isProgrammaticCodeChange = false;
            }

            if (_productCodeOrigin != ProductCodeOrigin.Manual)
            {
                SetProductCodeProgrammatically(trimmed, ProductCodeOrigin.AutoFromLabel,
                    "Etiketteki EAN-13 barkodundan otomatik alındı.");
            }

            var srcSuffix = string.IsNullOrWhiteSpace(sourceLabel) ? "" : $" ({sourceLabel})";
            StatusMessage = $"EAN-13 ve Ürün Kodu etiketten okundu: {trimmed}{srcSuffix}";
            return;
        }

        var (labelCode, labelName) = ExtractLabelInfo(trimmed);
        if (!string.IsNullOrWhiteSpace(labelCode))
        {
            SetProductCodeProgrammatically(labelCode, ProductCodeOrigin.AutoFromLabel,
                "Etiketteki koddan otomatik alındı.");

            if (!string.IsNullOrWhiteSpace(labelName) && string.IsNullOrWhiteSpace(ProductName))
            {
                ProductName = labelName;
            }

            var srcSuffix = string.IsNullOrWhiteSpace(sourceLabel) ? "" : $" ({sourceLabel})";
            StatusMessage = $"Etiket kodu okundu: {labelCode}{srcSuffix}";
        }
        else
        {
            StatusMessage = $"Etiket okundu ancak geçerli bir ürün kodu çıkarılamadı: {trimmed}";
        }
    }

    public static bool IsValidEan13(string? value)
    {
        if (string.IsNullOrWhiteSpace(value) || value.Length != 13) return false;
        int sum = 0;
        for (int i = 0; i < 12; i++)
        {
            if (value[i] < '0' || value[i] > '9') return false;
            int d = value[i] - '0';
            sum += (i % 2 == 0) ? d : d * 3;
        }
        if (value[12] < '0' || value[12] > '9') return false;
        int check = (10 - (sum % 10)) % 10;
        return (value[12] - '0') == check;
    }

    public static (string? Code, string? Name) ExtractLabelInfo(string rawText)
    {
        var text = (rawText ?? string.Empty).Trim();
        if (string.IsNullOrEmpty(text)) return (null, null);

        string? extractedCode = null;
        string? extractedName = null;

        var codeMatch = Regex.Match(
            text,
            @"(?:SKU|KOD|CODE|PRD|REF|MODEL|URUN_KODU|PRODUCT_CODE)\s*[:=]\s*([A-Za-z0-9._/\-]{2,40})",
            RegexOptions.IgnoreCase);
        if (codeMatch.Success)
            extractedCode = codeMatch.Groups[1].Value.Trim().ToUpperInvariant();

        var nameMatch = Regex.Match(
            text,
            @"(?:NAME|AD|URUN|PRODUCT|PRODUCT_NAME|TITLE)\s*[:=]\s*([^;|\n\r]{2,120})",
            RegexOptions.IgnoreCase);
        if (nameMatch.Success)
            extractedName = nameMatch.Groups[1].Value.Trim();

        if (!string.IsNullOrEmpty(extractedCode))
            return (extractedCode.Length > 50 ? extractedCode[..50] : extractedCode, extractedName);

        if (text.Length <= 50 && !Regex.IsMatch(text, @"^https?://", RegexOptions.IgnoreCase))
        {
            var cleaned = Regex.Replace(text, @"\s+", "-").Trim('-');
            if (Regex.IsMatch(cleaned, @"^[A-Za-z0-9._/\-]{2,50}$"))
                return (cleaned.ToUpperInvariant(), extractedName);
        }

        return (null, extractedName);
    }

    public static string GenerateProductCodeFromName(string productName)
    {
        var norm = NormalizeTurkishAscii(productName);
        var matches = Regex.Matches(norm, @"[A-Z0-9]+");
        var tokens = matches.Select(m => m.Value).Where(v => v.Length > 0).ToList();

        byte[] hashBytes = SHA1.HashData(Encoding.UTF8.GetBytes(norm.Length > 0 ? norm : "PRD"));
        int num3 = (((hashBytes[0] << 8) | hashBytes[1]) % 900) + 100;

        if (tokens.Count == 0)
            return $"PRD-{num3}";

        var wordParts = new List<string>();
        string? specPart = null;
        foreach (var tok in tokens)
        {
            bool hasDigit = tok.Any(char.IsDigit);
            if (hasDigit && specPart == null && tok.Length <= 8)
            {
                specPart = tok;
            }
            else if (!hasDigit && wordParts.Count < 2)
            {
                int take = tokens.Count == 1 ? Math.Min(4, tok.Length) : Math.Min(3, tok.Length);
                wordParts.Add(tok[..take]);
            }
            else if (wordParts.Count < 2 && tok.Length <= 6)
            {
                wordParts.Add(tok);
            }
        }

        if (wordParts.Count == 0)
            wordParts.Add(tokens[0][..Math.Min(6, tokens[0].Length)]);

        string candidate = specPart != null
            ? $"{string.Join("-", wordParts)}-{specPart}"
            : $"{string.Join("-", wordParts)}-{num3}";

        return candidate.Length > 45 ? candidate[..45] : candidate;
    }

    private static string NormalizeTurkishAscii(string text)
    {
        if (string.IsNullOrEmpty(text)) return string.Empty;
        var sb = new StringBuilder(text.Length);
        foreach (var ch in text)
        {
            sb.Append(ch switch
            {
                'ç' or 'Ç' => 'C',
                'ğ' or 'Ğ' => 'G',
                'ı' or 'İ' => 'I',
                'ö' or 'Ö' => 'O',
                'ş' or 'Ş' => 'S',
                'ü' or 'Ü' => 'U',
                _ => ch
            });
        }

        var nfkd = sb.ToString().Normalize(NormalizationForm.FormD);
        var clean = new StringBuilder(nfkd.Length);
        foreach (var ch in nfkd)
        {
            if (CharUnicodeInfo.GetUnicodeCategory(ch) != UnicodeCategory.NonSpacingMark)
                clean.Append(char.ToUpperInvariant(ch));
        }
        return clean.ToString();
    }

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
        var result = await CameraMediaHelper.PickFromFileAsync("EAN-13 / Etiket Görseli Seçin", Logger);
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
            StatusMessage = "Sunucu çözücüsü ile etiket/barkod okunuyor...";
            var scan = await _apiService.ScanCodeFromImageAsync(result);
            if (!string.IsNullOrWhiteSpace(scan.DetectedCode))
            {
                ApplyScannedLabelCode(scan.DetectedCode, $"{scan.CodeType} / {scan.DecoderUsed}");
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
                ApplyScannedLabelCode(result.DetectedBarcode, "fotoğraftan otomatik");
            if (!string.IsNullOrWhiteSpace(result.DetectedLabelCode) &&
                !string.Equals(result.DetectedLabelCode, result.DetectedBarcode, StringComparison.OrdinalIgnoreCase))
            {
                ApplyScannedLabelCode(result.DetectedLabelCode, "etiket QR");
            }
            if (!string.IsNullOrWhiteSpace(result.DetectedProductName) && string.IsNullOrWhiteSpace(ProductName))
            {
                ProductName = result.DetectedProductName;
            }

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

            LastTopQuadNorm = result.TopQuadNorm is { Count: >= 8 }
                ? result.TopQuadNorm.Take(8).ToArray()
                : MeasurementBoxAdjustPage.NormalizeToQuad8(LastTopBoxNorm);
            LastSideQuadNorm = result.SideQuadNorm is { Count: >= 8 }
                ? result.SideQuadNorm.Take(8).ToArray()
                : MeasurementBoxAdjustPage.NormalizeToQuad8(LastSideBoxNorm);

            LastTopAltQuadsNorm = result.TopAltQuadsNorm?
                .Where(q => q is { Count: >= 8 })
                .Select(q => q.Take(8).ToArray())
                .ToList() ?? new List<double[]> { LastTopQuadNorm };
            LastSideAltQuadsNorm = result.SideAltQuadsNorm?
                .Where(q => q is { Count: >= 8 })
                .Select(q => q.Take(8).ToArray())
                .ToList() ?? new List<double[]> { LastSideQuadNorm };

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
            LastTopQuadNorm = (double[])adj.QuadNorm.Clone();
            Width = adj.PrimaryCm;
            Length = adj.SecondaryCm;
            StatusMessage = $"Üst köşeler güncellendi: {Width} × {Length} × {Height} cm ({VolumeCm3:N1} cm³)";
        }
        else
        {
            LastSideQuadNorm = (double[])adj.QuadNorm.Clone();
            Height = adj.PrimaryCm;
            StatusMessage = $"Yan köşeler güncellendi: {Width} × {Length} × {Height} cm ({VolumeCm3:N1} cm³)";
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
        if (string.IsNullOrWhiteSpace(ProductName))
        {
            StatusMessage = "Ürün Adı zorunludur (Ürün Kodu etiketten veya ürün adından otomatik üretilir).";
            return;
        }
        if (Width <= 0 || Length <= 0 || Height <= 0)
        {
            StatusMessage = "Genişlik, Uzunluk ve Yükseklik sıfırdan büyük olmalıdır.";
            return;
        }

        if (string.IsNullOrWhiteSpace(ProductCode))
        {
            var cleanEan = (Ean13 ?? string.Empty).Trim();
            if (IsValidEan13(cleanEan) && !cleanEan.StartsWith("200", StringComparison.Ordinal))
                SetProductCodeProgrammatically(cleanEan, ProductCodeOrigin.AutoFromLabel, "Etiketteki EAN-13 barkodundan alındı.");
            else
                SetProductCodeProgrammatically(GenerateProductCodeFromName(ProductName), ProductCodeOrigin.AutoFromName, "Ürün adından otomatik üretildi.");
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
            if (!string.IsNullOrWhiteSpace(response.Product.ProductCode))
                SetProductCodeProgrammatically(response.Product.ProductCode, _productCodeOrigin, "Kayıtlı ürün kodu.");

            PackingRecommendationSummary = response.BinPackingSimulation.SummaryText;
            PackingRecommendations.Clear();
            foreach (var rec in response.BinPackingSimulation.Recommendations)
                PackingRecommendations.Add(rec);

            StatusMessage = $"Ürün kaydedildi (Kod: {ProductCode}, EAN-13: {Ean13}). {PackingRecommendationSummary}";
        }
        finally
        {
            IsBusy = false;
        }
    }
}

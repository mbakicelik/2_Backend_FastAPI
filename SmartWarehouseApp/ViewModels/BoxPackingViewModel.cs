using System;
using System.Collections.ObjectModel;
using System.Threading.Tasks;
using System.Windows.Input;
using SmartWarehouse.Client.Models;
using SmartWarehouse.Client.Services;

namespace SmartWarehouse.Client.ViewModels;

/// <summary>
/// Modül 3: Koli Paketleme ve Adresleme.
/// P2-6: Fire-and-forget `_ = ...` kaldırıldı; OpenBoxes yenileme sırasında seçim döngüsü
/// `_isRefreshingLists` bayrağı ile engellendi; boş catch blokları kaldırıldı.
/// </summary>
public class BoxPackingViewModel : BaseViewModel
{
    private readonly IWarehouseApiService _apiService;
    private bool _isRefreshingLists;

    private BoxTypeDto? _selectedBoxType;
    private ExistingBoxSummaryDto? _selectedExistingBox;
    private ProductSummaryDto? _selectedCatalogProduct;
    private string _activeBoxQrCode = string.Empty;
    private string _scannedProductEan13 = string.Empty;
    private int _quantityToPack = 1;
    private decimal _volumeFillPct;
    private decimal _weightFillPct;
    private double _volumeProgress;
    private double _weightProgress;

    public BoxPackingViewModel(IWarehouseApiService apiService, IFileLoggerService logger) : base(logger)
    {
        _apiService = apiService;
        StartNewBoxCommand = new SafeAsyncRelayCommand(StartNewBoxAsync, ex => HandleCommandError(ex, "Yeni koli açılamadı"));
        RefreshOpenBoxesCommand = new SafeAsyncRelayCommand(InitializeDataAsync, ex => HandleCommandError(ex, "Veriler yenilenemedi"));
        LoadExistingBoxByQrCommand = new SafeAsyncRelayCommand(LoadExistingBoxByQrAsync, ex => HandleCommandError(ex, "Koli detayı yüklenemedi"));
        ScanBoxQrViaCameraCommand = new SafeAsyncRelayCommand(ScanBoxQrViaCameraAsync, ex => HandleCommandError(ex, "Koli QR tarama hatası"));
        ScanProductBarcodeViaCameraCommand = new SafeAsyncRelayCommand(ScanProductBarcodeViaCameraAsync, ex => HandleCommandError(ex, "Ürün barkod tarama hatası"));
        AddProductToBoxCommand = new SafeAsyncRelayCommand(AddProductToBoxAsync, ex => HandleCommandError(ex, "Koliye ürün eklenemedi"));
        SealActiveBoxCommand = new SafeAsyncRelayCommand(SealActiveBoxAsync, ex => HandleCommandError(ex, "Koli mühürlenemedi"));
    }

    public ObservableCollection<BoxTypeDto> AvailableBoxTypes { get; } = new();
    public ObservableCollection<ExistingBoxSummaryDto> OpenBoxes { get; } = new();
    public ObservableCollection<ProductSummaryDto> CatalogProducts { get; } = new();
    public ObservableCollection<BoxItemDetailDto> CurrentBoxItems { get; } = new();

    public BoxTypeDto? SelectedBoxType { get => _selectedBoxType; set => SetProperty(ref _selectedBoxType, value); }

    public ExistingBoxSummaryDto? SelectedExistingBox
    {
        get => _selectedExistingBox;
        set
        {
            if (SetProperty(ref _selectedExistingBox, value) && !_isRefreshingLists && value != null)
            {
                ActiveBoxQrCode = value.BoxQrCode;
                if (LoadExistingBoxByQrCommand.CanExecute(null))
                    LoadExistingBoxByQrCommand.Execute(null);
            }
        }
    }

    public ProductSummaryDto? SelectedCatalogProduct
    {
        get => _selectedCatalogProduct;
        set
        {
            if (SetProperty(ref _selectedCatalogProduct, value) && value != null)
                ScannedProductEan13 = value.Ean13;
        }
    }

    public string ActiveBoxQrCode { get => _activeBoxQrCode; set => SetProperty(ref _activeBoxQrCode, value); }
    public string ScannedProductEan13 { get => _scannedProductEan13; set => SetProperty(ref _scannedProductEan13, value); }
    public int QuantityToPack { get => _quantityToPack; set => SetProperty(ref _quantityToPack, value < 1 ? 1 : value); }
    public decimal VolumeFillPct { get => _volumeFillPct; set => SetProperty(ref _volumeFillPct, value); }
    public decimal WeightFillPct { get => _weightFillPct; set => SetProperty(ref _weightFillPct, value); }
    public double VolumeProgress { get => _volumeProgress; set => SetProperty(ref _volumeProgress, value); }
    public double WeightProgress { get => _weightProgress; set => SetProperty(ref _weightProgress, value); }

    public ICommand StartNewBoxCommand { get; }
    public ICommand RefreshOpenBoxesCommand { get; }
    public ICommand LoadExistingBoxByQrCommand { get; }
    public ICommand ScanBoxQrViaCameraCommand { get; }
    public ICommand ScanProductBarcodeViaCameraCommand { get; }
    public ICommand AddProductToBoxCommand { get; }
    public ICommand SealActiveBoxCommand { get; }

    public async Task InitializeDataAsync()
    {
        try
        {
            IsBusy = true;
            _isRefreshingLists = true;

            var types = await _apiService.GetActiveBoxTypesAsync();
            AvailableBoxTypes.Clear();
            foreach (var t in types) AvailableBoxTypes.Add(t);

            var open = await _apiService.GetBoxesAsync(onlyOpen: true);
            OpenBoxes.Clear();
            foreach (var b in open) OpenBoxes.Add(b);

            var prods = await _apiService.GetProductsAsync();
            CatalogProducts.Clear();
            foreach (var p in prods) CatalogProducts.Add(p);
        }
        finally
        {
            _isRefreshingLists = false;
            IsBusy = false;
        }
    }

    private async Task StartNewBoxAsync()
    {
        if (SelectedBoxType == null)
        {
            StatusMessage = "Lütfen önce bir koli tipi seçiniz.";
            return;
        }

        try
        {
            IsBusy = true;
            var created = await _apiService.StartNewBoxAsync(SelectedBoxType.BoxTypeId);
            ActiveBoxQrCode = created.BoxQrCode;
            CurrentBoxItems.Clear();
            VolumeFillPct = 0; WeightFillPct = 0; VolumeProgress = 0; WeightProgress = 0;
            StatusMessage = $"Yeni koli açıldı: {created.BoxQrCode} ({created.BoxTypeCode})";
            await InitializeDataAsync();
        }
        finally
        {
            IsBusy = false;
        }
    }

    public async Task LoadExistingBoxByQrAsync()
    {
        if (string.IsNullOrWhiteSpace(ActiveBoxQrCode)) return;
        try
        {
            IsBusy = true;
            var details = await _apiService.GetBoxDetailsByQrAsync(ActiveBoxQrCode.Trim());
            ApplyBoxDetails(details);
            StatusMessage = $"Koli yüklendi: {details.BoxQrCode} ({details.StatusDescription})";
        }
        finally
        {
            IsBusy = false;
        }
    }

    private async Task ScanBoxQrViaCameraAsync()
    {
        var img = await CameraMediaHelper.CaptureFromCameraAsync("Koli QR Kodunu Okutun", Logger);
        if (!img.IsSuccess) { StatusMessage = img.ErrorMessage ?? "QR görseli alınamadı."; return; }

        try
        {
            IsBusy = true;
            var scan = await _apiService.ScanCodeFromImageAsync(img);
            if (!string.IsNullOrWhiteSpace(scan.DetectedCode))
            {
                ActiveBoxQrCode = scan.DetectedCode;
                await LoadExistingBoxByQrAsync();
            }
        }
        finally
        {
            IsBusy = false;
        }
    }

    private async Task ScanProductBarcodeViaCameraAsync()
    {
        var img = await CameraMediaHelper.CaptureFromCameraAsync("Ürün EAN-13 Barkodunu Okutun", Logger);
        if (!img.IsSuccess) { StatusMessage = img.ErrorMessage ?? "Barkod görseli alınamadı."; return; }

        try
        {
            IsBusy = true;
            var scan = await _apiService.ScanCodeFromImageAsync(img);
            if (!string.IsNullOrWhiteSpace(scan.DetectedCode))
            {
                ScannedProductEan13 = scan.DetectedCode;
                StatusMessage = $"Ürün barkodu okundu: {ScannedProductEan13}";
            }
        }
        finally
        {
            IsBusy = false;
        }
    }

    private async Task AddProductToBoxAsync()
    {
        if (string.IsNullOrWhiteSpace(ActiveBoxQrCode) || string.IsNullOrWhiteSpace(ScannedProductEan13))
        {
            StatusMessage = "Aktif Koli QR kodu ve Ürün EAN-13 barkodu zorunludur.";
            return;
        }

        try
        {
            IsBusy = true;
            var updated = await _apiService.AddProductToBoxAsync(ActiveBoxQrCode.Trim(), ScannedProductEan13.Trim(), QuantityToPack, true);
            ApplyBoxDetails(updated);
            StatusMessage = $"Ürün eklendi! Güncel doluluk: %{updated.Occupancy.VolumeFillPercentage}";
        }
        finally
        {
            IsBusy = false;
        }
    }

    private async Task SealActiveBoxAsync()
    {
        if (string.IsNullOrWhiteSpace(ActiveBoxQrCode)) return;
        try
        {
            IsBusy = true;
            var sealedBox = await _apiService.SealBoxAsync(ActiveBoxQrCode.Trim());
            ApplyBoxDetails(sealedBox);
            StatusMessage = $"Koli mühürlendi: {sealedBox.BoxQrCode}";
            await InitializeDataAsync();
        }
        finally
        {
            IsBusy = false;
        }
    }

    private void ApplyBoxDetails(BoxDetailsResponseDto details)
    {
        VolumeFillPct = details.Occupancy.VolumeFillPercentage;
        WeightFillPct = details.Occupancy.WeightFillPercentage ?? 0;
        VolumeProgress = Math.Clamp((double)VolumeFillPct / 100.0, 0.0, 1.0);
        WeightProgress = Math.Clamp((double)WeightFillPct / 100.0, 0.0, 1.0);
        CurrentBoxItems.Clear();
        foreach (var item in details.Items)
            CurrentBoxItems.Add(item);
    }
}

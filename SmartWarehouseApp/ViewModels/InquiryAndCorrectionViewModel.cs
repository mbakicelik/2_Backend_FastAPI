using System;
using System.Collections.ObjectModel;
using System.Threading.Tasks;
using System.Windows.Input;
using SmartWarehouse.Client.Models;
using SmartWarehouse.Client.Services;

namespace SmartWarehouse.Client.ViewModels;

/// <summary>Modül 4: Sorgulama, Doğrulama, Sevk ve İptal/Silme (P2-6).</summary>
public class InquiryAndCorrectionViewModel : BaseViewModel
{
    private readonly IWarehouseApiService _apiService;
    private string _queryProductEan13 = string.Empty;
    private string _queryBoxQrCode = string.Empty;
    private string _productSummaryText = string.Empty;
    private string _boxSummaryText = string.Empty;

    public InquiryAndCorrectionViewModel(IWarehouseApiService apiService, IFileLoggerService logger) : base(logger)
    {
        _apiService = apiService;
        SearchProductCommand = new SafeAsyncRelayCommand(SearchProductAsync, ex => HandleCommandError(ex, "Ürün sorgu hatası"));
        SearchBoxCommand = new SafeAsyncRelayCommand(SearchBoxAsync, ex => HandleCommandError(ex, "Koli sorgu hatası"));
        RemoveOneUnitCommand = new SafeAsyncRelayCommand(p => RemoveItemAsync(p as BoxItemDetailDto, 1), ex => HandleCommandError(ex, "Ürün eksiltme hatası"));
        RemoveAllUnitsCommand = new SafeAsyncRelayCommand(p => RemoveItemAsync(p as BoxItemDetailDto, null), ex => HandleCommandError(ex, "Ürün silme hatası"));
        ShipBoxCommand = new SafeAsyncRelayCommand(ShipBoxAsync, ex => HandleCommandError(ex, "Sevk işlemi hatası"));
    }

    public ObservableCollection<ProductBoxLocationDto> ProductLocations { get; } = new();
    public ObservableCollection<BoxItemDetailDto> QueriedBoxItems { get; } = new();

    public string QueryProductEan13 { get => _queryProductEan13; set => SetProperty(ref _queryProductEan13, value); }
    public string QueryBoxQrCode { get => _queryBoxQrCode; set => SetProperty(ref _queryBoxQrCode, value); }
    public string ProductSummaryText { get => _productSummaryText; set => SetProperty(ref _productSummaryText, value); }
    public string BoxSummaryText { get => _boxSummaryText; set => SetProperty(ref _boxSummaryText, value); }

    public ICommand SearchProductCommand { get; }
    public ICommand SearchBoxCommand { get; }
    public ICommand RemoveOneUnitCommand { get; }
    public ICommand RemoveAllUnitsCommand { get; }
    public ICommand ShipBoxCommand { get; }

    public async Task SearchProductAsync()
    {
        if (string.IsNullOrWhiteSpace(QueryProductEan13)) { StatusMessage = "Lütfen EAN-13 giriniz."; return; }
        try
        {
            IsBusy = true;
            var res = await _apiService.GetProductByEan13Async(QueryProductEan13.Trim());
            ProductSummaryText = $"{res.ProductName} ({res.ProductCode}) — Toplam Paketli: {res.TotalPackagedQuantity} adet";
            ProductLocations.Clear();
            foreach (var loc in res.LocatedInBoxes) ProductLocations.Add(loc);
            StatusMessage = "Ürün sorgulandı.";
        }
        finally
        {
            IsBusy = false;
        }
    }

    public async Task SearchBoxAsync()
    {
        if (string.IsNullOrWhiteSpace(QueryBoxQrCode)) { StatusMessage = "Lütfen Koli QR kodu giriniz."; return; }
        try
        {
            IsBusy = true;
            var res = await _apiService.GetBoxDetailsByQrAsync(QueryBoxQrCode.Trim());
            BoxSummaryText = $"{res.BoxQrCode} | {res.StatusDescription} | Doluluk: %{res.Occupancy.VolumeFillPercentage} ({res.Occupancy.CurrentWeightKg} kg)";
            QueriedBoxItems.Clear();
            foreach (var item in res.Items) QueriedBoxItems.Add(item);
            StatusMessage = "Koli içeriği yüklendi.";
        }
        finally
        {
            IsBusy = false;
        }
    }

    private async Task RemoveItemAsync(BoxItemDetailDto? item, int? qty)
    {
        if (item == null || string.IsNullOrWhiteSpace(QueryBoxQrCode)) return;
        try
        {
            IsBusy = true;
            var updated = await _apiService.RemoveProductFromBoxAsync(QueryBoxQrCode.Trim(), item.Ean13, qty);
            BoxSummaryText = $"{updated.BoxQrCode} | {updated.StatusDescription} | Doluluk: %{updated.Occupancy.VolumeFillPercentage}";
            QueriedBoxItems.Clear();
            foreach (var bi in updated.Items) QueriedBoxItems.Add(bi);
            StatusMessage = "Koli içeriği güncellendi.";
        }
        finally
        {
            IsBusy = false;
        }
    }

    private async Task ShipBoxAsync()
    {
        if (string.IsNullOrWhiteSpace(QueryBoxQrCode)) return;
        try
        {
            IsBusy = true;
            var shipped = await _apiService.ShipBoxAsync(QueryBoxQrCode.Trim());
            BoxSummaryText = $"{shipped.BoxQrCode} | {shipped.StatusDescription}";
            StatusMessage = $"Koli sevk edildi: {shipped.BoxQrCode}";
        }
        finally
        {
            IsBusy = false;
        }
    }
}

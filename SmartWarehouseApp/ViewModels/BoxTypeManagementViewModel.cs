using System;
using System.Collections.ObjectModel;
using System.Threading.Tasks;
using System.Windows.Input;
using SmartWarehouse.Client.Models;
using SmartWarehouse.Client.Services;

namespace SmartWarehouse.Client.ViewModels;

/// <summary>Modül 2: Koli Tipleri Yönetimi (P2-5: boş başlangıç değerleri, P0-6: güvenli hata yönetimi).</summary>
public class BoxTypeManagementViewModel : BaseViewModel
{
    private readonly IWarehouseApiService _apiService;
    private string _typeCode = string.Empty;
    private string _typeName = string.Empty;
    private decimal _width;
    private decimal _length;
    private decimal _height;
    private decimal _maxVolumeCm3;
    private decimal? _maxWeightCapacityKg;

    public BoxTypeManagementViewModel(IWarehouseApiService apiService, IFileLoggerService logger) : base(logger)
    {
        _apiService = apiService;
        MeasureBoxViaCameraCommand = new SafeAsyncRelayCommand(MeasureBoxViaCameraAsync, ex => HandleCommandError(ex, "Koli ölçüm hatası"));
        SaveBoxTypeCommand = new SafeAsyncRelayCommand(SaveBoxTypeAsync, ex => HandleCommandError(ex, "Koli tipi kayıt hatası"));
        LoadBoxTypesCommand = new SafeAsyncRelayCommand(LoadBoxTypesAsync, ex => HandleCommandError(ex, "Koli tipleri yüklenemedi"));
    }

    public ObservableCollection<BoxTypeDto> ActiveBoxTypes { get; } = new();

    public string TypeCode { get => _typeCode; set => SetProperty(ref _typeCode, value); }
    public string TypeName { get => _typeName; set => SetProperty(ref _typeName, value); }
    public decimal Width { get => _width; set { if (SetProperty(ref _width, value)) RecalcVol(); } }
    public decimal Length { get => _length; set { if (SetProperty(ref _length, value)) RecalcVol(); } }
    public decimal Height { get => _height; set { if (SetProperty(ref _height, value)) RecalcVol(); } }
    public decimal MaxVolumeCm3 { get => _maxVolumeCm3; set => SetProperty(ref _maxVolumeCm3, value); }
    public decimal? MaxWeightCapacityKg { get => _maxWeightCapacityKg; set => SetProperty(ref _maxWeightCapacityKg, value); }

    public ICommand MeasureBoxViaCameraCommand { get; }
    public ICommand SaveBoxTypeCommand { get; }
    public ICommand LoadBoxTypesCommand { get; }

    private void RecalcVol() => MaxVolumeCm3 = Math.Round(_width * _length * _height, 2);

    public async Task MeasureBoxFromImagesAsync(CapturedImageResult top, CapturedImageResult side)
    {
        try
        {
            IsBusy = true;
            StatusMessage = "5×5 cm ArUco ile koli ölçüleri hesaplanıyor...";
            var res = await _apiService.MeasureDualAngleAsync(top, side);
            Width = res.Width;
            Length = res.Length;
            Height = res.Height;
            MaxVolumeCm3 = res.VolumeCm3;
            StatusMessage = $"Koli ölçüldü: {Width} × {Length} × {Height} cm (Güven: %{Math.Round(res.Confidence * 100, 0)})";
        }
        finally
        {
            IsBusy = false;
        }
    }

    private async Task MeasureBoxViaCameraAsync()
    {
        var top = await CameraMediaHelper.PickFromFileAsync("Koli Üst Görseli Seçin (5x5 cm ArUco)", Logger);
        if (!top.IsSuccess) { StatusMessage = top.ErrorMessage ?? "Üst görsel alınamadı."; return; }

        var side = await CameraMediaHelper.PickFromFileAsync("Koli Yan Görseli Seçin (5x5 cm ArUco)", Logger);
        if (!side.IsSuccess) { StatusMessage = side.ErrorMessage ?? "Yan görsel alınamadı."; return; }

        await MeasureBoxFromImagesAsync(top, side);
    }

    private async Task SaveBoxTypeAsync()
    {
        if (string.IsNullOrWhiteSpace(TypeCode) || string.IsNullOrWhiteSpace(TypeName))
        {
            StatusMessage = "Koli Tipi Kodu ve Adı zorunludur.";
            return;
        }
        if (Width <= 0 || Length <= 0 || Height <= 0)
        {
            StatusMessage = "Koli boyutları sıfırdan büyük olmalıdır.";
            return;
        }

        try
        {
            IsBusy = true;
            var created = await _apiService.CreateBoxTypeAsync(new BoxTypeCreateRequestDto
            {
                TypeCode = TypeCode.Trim(),
                TypeName = TypeName.Trim(),
                Width = Width,
                Length = Length,
                Height = Height,
                MaxWeightCapacity = MaxWeightCapacityKg,
                IsActive = true
            });
            ActiveBoxTypes.Add(created);
            StatusMessage = $"'{created.TypeCode}' koli tipi kaydedildi.";
        }
        finally
        {
            IsBusy = false;
        }
    }

    public async Task LoadBoxTypesAsync()
    {
        try
        {
            IsBusy = true;
            var list = await _apiService.GetActiveBoxTypesAsync();
            ActiveBoxTypes.Clear();
            foreach (var bt in list)
                ActiveBoxTypes.Add(bt);
        }
        finally
        {
            IsBusy = false;
        }
    }
}

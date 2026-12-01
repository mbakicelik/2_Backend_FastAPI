using System;
using Microsoft.Maui.Controls;
using Microsoft.Maui.Graphics;
using SmartWarehouse.Client.Converters;
using SmartWarehouse.Client.Services;
using SmartWarehouse.Client.ViewModels;

namespace SmartWarehouse.Client.Views;

public class BoxTypeManagementPage : ContentPage
{
    private readonly BoxTypeManagementViewModel _vm;
    private readonly IFileLoggerService _logger;
    private static readonly TurkishDecimalConverter DecimalConv = new();

    public BoxTypeManagementPage(BoxTypeManagementViewModel viewModel, IFileLoggerService logger)
    {
        _vm = viewModel;
        _logger = logger;
        BindingContext = _vm;
        Title = "Koli Tipleri";

        var codeEntry = new Entry { Placeholder = "Koli Tipi Kodu (örn. KOLI-M-01)" };
        codeEntry.SetBinding(Entry.TextProperty, nameof(BoxTypeManagementViewModel.TypeCode));

        var nameEntry = new Entry { Placeholder = "Koli Tipi Adı" };
        nameEntry.SetBinding(Entry.TextProperty, nameof(BoxTypeManagementViewModel.TypeName));

        var wEntry = new Entry { Placeholder = "Genişlik (cm)", Keyboard = Keyboard.Numeric };
        wEntry.SetBinding(Entry.TextProperty, nameof(BoxTypeManagementViewModel.Width), BindingMode.TwoWay, DecimalConv);

        var lEntry = new Entry { Placeholder = "Uzunluk (cm)", Keyboard = Keyboard.Numeric };
        lEntry.SetBinding(Entry.TextProperty, nameof(BoxTypeManagementViewModel.Length), BindingMode.TwoWay, DecimalConv);

        var hEntry = new Entry { Placeholder = "Yükseklik (cm)", Keyboard = Keyboard.Numeric };
        hEntry.SetBinding(Entry.TextProperty, nameof(BoxTypeManagementViewModel.Height), BindingMode.TwoWay, DecimalConv);

        var wtEntry = new Entry { Placeholder = "Maksimum Ağırlık Kapasitesi (kg)", Keyboard = Keyboard.Numeric };
        wtEntry.SetBinding(Entry.TextProperty, nameof(BoxTypeManagementViewModel.MaxWeightCapacityKg), BindingMode.TwoWay, DecimalConv);

        var measureBtn = new Button { Text = "Kamera ile Koli Ölç (5x5 ArUco)", Command = _vm.MeasureBoxViaCameraCommand };
        var saveBtn = new Button { Text = "Koli Tipini Kaydet", Command = _vm.SaveBoxTypeCommand, BackgroundColor = Color.FromArgb("#1D4ED8"), TextColor = Colors.White };

        var statusLbl = new Label { FontSize = 13 };
        statusLbl.SetBinding(Label.TextProperty, nameof(BoxTypeManagementViewModel.StatusMessage));

        var list = new CollectionView
        {
            HeightRequest = 220,
            ItemTemplate = new DataTemplate(() =>
            {
                var lbl = new Label { Padding = new Thickness(4, 6), FontSize = 13 };
                lbl.SetBinding(Label.TextProperty, nameof(Models.BoxTypeDto.DisplayTitle));
                return lbl;
            })
        };
        list.SetBinding(ItemsView.ItemsSourceProperty, nameof(BoxTypeManagementViewModel.ActiveBoxTypes));

        Content = new ScrollView
        {
            Content = new VerticalStackLayout
            {
                Padding = 16,
                Spacing = 10,
                Children =
                {
                    new Label { Text = "Modül 2 — Koli Tipleri Yönetimi", FontSize = 18, FontAttributes = FontAttributes.Bold },
                    codeEntry, nameEntry, wEntry, lEntry, hEntry, wtEntry,
                    measureBtn, saveBtn, statusLbl, list
                }
            }
        };
    }

    protected override async void OnAppearing()
    {
        base.OnAppearing();
        try
        {
            await _vm.LoadBoxTypesAsync();
        }
        catch (Exception ex)
        {
            _logger.Error("BoxTypeManagementPage.OnAppearing hatası", ex);
            _vm.StatusMessage = $"Koli tipleri yüklenemedi: {ex.Message}";
        }
    }
}

using Microsoft.Maui.Controls;
using Microsoft.Maui.Graphics;
using SmartWarehouse.Client.ViewModels;

namespace SmartWarehouse.Client.Views;

public class InquiryAndCorrectionPage : ContentPage
{
    public InquiryAndCorrectionPage(InquiryAndCorrectionViewModel viewModel)
    {
        BindingContext = viewModel;
        Title = "Sorgula";

        var prodEntry = new Entry { Placeholder = "Ürün EAN-13 Barkodu" };
        prodEntry.SetBinding(Entry.TextProperty, nameof(InquiryAndCorrectionViewModel.QueryProductEan13));
        var prodSearchBtn = new Button { Text = "Ürünü Sorgula", Command = viewModel.SearchProductCommand };
        var prodSummary = new Label { FontAttributes = FontAttributes.Bold };
        prodSummary.SetBinding(Label.TextProperty, nameof(InquiryAndCorrectionViewModel.ProductSummaryText));

        var locList = new CollectionView
        {
            HeightRequest = 140,
            ItemTemplate = new DataTemplate(() =>
            {
                var lbl = new Label { Padding = new Thickness(4, 5), FontSize = 13 };
                lbl.SetBinding(Label.TextProperty, nameof(Models.ProductBoxLocationDto.LocationLine));
                return lbl;
            })
        };
        locList.SetBinding(ItemsView.ItemsSourceProperty, nameof(InquiryAndCorrectionViewModel.ProductLocations));

        var boxEntry = new Entry { Placeholder = "Koli QR Kodu (BOX-YYYYMMDD-XXXXX)" };
        boxEntry.SetBinding(Entry.TextProperty, nameof(InquiryAndCorrectionViewModel.QueryBoxQrCode));
        var boxSearchBtn = new Button { Text = "Koliyi Sorgula", Command = viewModel.SearchBoxCommand };
        var shipBtn = new Button { Text = "Mühürlü Koliyi Sevk Et", Command = viewModel.ShipBoxCommand, BackgroundColor = Color.FromArgb("#1D4ED8"), TextColor = Colors.White };

        var boxSummary = new Label { FontAttributes = FontAttributes.Bold };
        boxSummary.SetBinding(Label.TextProperty, nameof(InquiryAndCorrectionViewModel.BoxSummaryText));

        var boxItemsList = new CollectionView
        {
            HeightRequest = 200,
            ItemTemplate = new DataTemplate(() =>
            {
                var lbl = new Label { VerticalOptions = LayoutOptions.Center, FontSize = 13 };
                lbl.SetBinding(Label.TextProperty, nameof(Models.BoxItemDetailDto.ItemSummaryLine));

                var minusBtn = new Button { Text = "-1", WidthRequest = 48, Command = viewModel.RemoveOneUnitCommand };
                minusBtn.SetBinding(Button.CommandParameterProperty, ".");

                var delBtn = new Button { Text = "Sil", WidthRequest = 60, BackgroundColor = Color.FromArgb("#DC2626"), TextColor = Colors.White, Command = viewModel.RemoveAllUnitsCommand };
                delBtn.SetBinding(Button.CommandParameterProperty, ".");

                return new HorizontalStackLayout { Spacing = 6, Padding = new Thickness(0, 4), Children = { lbl, minusBtn, delBtn } };
            })
        };
        boxItemsList.SetBinding(ItemsView.ItemsSourceProperty, nameof(InquiryAndCorrectionViewModel.QueriedBoxItems));

        var statusLbl = new Label { FontSize = 13 };
        statusLbl.SetBinding(Label.TextProperty, nameof(InquiryAndCorrectionViewModel.StatusMessage));

        Content = new ScrollView
        {
            Content = new VerticalStackLayout
            {
                Padding = 16,
                Spacing = 10,
                Children =
                {
                    new Label { Text = "Modül 4 — Sorgulama, Sevk & İptal/Silme", FontSize = 18, FontAttributes = FontAttributes.Bold },
                    prodEntry, prodSearchBtn, prodSummary, locList,
                    boxEntry, new HorizontalStackLayout { Spacing = 8, Children = { boxSearchBtn, shipBtn } },
                    boxSummary, boxItemsList, statusLbl
                }
            }
        };
    }
}

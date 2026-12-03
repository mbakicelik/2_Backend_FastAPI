using Microsoft.Maui.Controls;

namespace SmartWarehouse.Client.Views;

/// <summary>
/// Tek-host kalıcı MainHostPage barındıran ultra-hızlı .NET MAUI Shell.
/// Sekme değişimlerinde Android Fragment yok edilip yeniden oluşturulmaz (&lt;1 ms geçiş).
/// </summary>
public class AppShell : Shell
{
    public AppShell(
        ProductMeasurementPage measurementPage,
        BoxTypeManagementPage boxTypePage,
        BoxPackingPage packingPage,
        InquiryAndCorrectionPage inquiryPage,
        SettingsPage settingsPage)
    {
        Title = "Akıllı Depo";
        Shell.SetNavBarIsVisible(this, false);
        Shell.SetTabBarIsVisible(this, false);

        var host = new MainHostPage(new ContentPage[]
        {
            measurementPage,
            boxTypePage,
            packingPage,
            inquiryPage,
            settingsPage
        });

        Items.Add(new ShellContent
        {
            Title = "Akıllı Depo",
            Route = "main",
            Content = host
        });
    }
}

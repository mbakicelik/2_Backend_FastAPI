using Microsoft.Maui.Controls;

namespace SmartWarehouse.Client.Views;

/// <summary>
/// P2-4: Singleton TabbedPage yerine gerçek .NET MAUI Shell (Transient kayıtlı).
/// Android Activity yeniden oluşturulduğunda 'Page already has a parent' hatasını önler.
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
        Title = "Akıllı Depo ve Koli Sistemi";

        var tabBar = new TabBar();
        tabBar.Items.Add(new ShellContent { Title = "Ürün Ölçüm", Route = "measurement", Content = measurementPage });
        tabBar.Items.Add(new ShellContent { Title = "Koli Tipleri", Route = "boxtypes", Content = boxTypePage });
        tabBar.Items.Add(new ShellContent { Title = "Paketleme", Route = "packing", Content = packingPage });
        tabBar.Items.Add(new ShellContent { Title = "Sorgula", Route = "inquiry", Content = inquiryPage });
        tabBar.Items.Add(new ShellContent { Title = "Ayarlar", Route = "settings", Content = settingsPage });

        Items.Add(tabBar);
    }
}

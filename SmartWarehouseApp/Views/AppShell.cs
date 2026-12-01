using Microsoft.Maui.Controls;
using Microsoft.Maui.Graphics;

namespace SmartWarehouse.Client.Views;

/// <summary>
/// P2-4: Singleton TabbedPage yerine gerçek .NET MAUI Shell (Transient kayıtlı).
/// Modern koyu lacivert üst çubuk ve net alt sekme barı ile yapılandırılmıştır.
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

        Shell.SetBackgroundColor(this, UiComponents.Navy);
        Shell.SetTitleColor(this, Colors.White);
        Shell.SetForegroundColor(this, Colors.White);
        Shell.SetTabBarBackgroundColor(this, UiComponents.Navy);
        Shell.SetTabBarTitleColor(this, Color.FromArgb("#38BDF8"));
        Shell.SetTabBarUnselectedColor(this, Color.FromArgb("#94A3B8"));

        var tabBar = new TabBar();
        tabBar.Items.Add(new ShellContent { Title = "Ölçüm", Route = "measurement", Content = measurementPage });
        tabBar.Items.Add(new ShellContent { Title = "Koli Tipi", Route = "boxtypes", Content = boxTypePage });
        tabBar.Items.Add(new ShellContent { Title = "Paketle", Route = "packing", Content = packingPage });
        tabBar.Items.Add(new ShellContent { Title = "Sorgula", Route = "inquiry", Content = inquiryPage });
        tabBar.Items.Add(new ShellContent { Title = "Ayarlar", Route = "settings", Content = settingsPage });

        Items.Add(tabBar);
    }
}

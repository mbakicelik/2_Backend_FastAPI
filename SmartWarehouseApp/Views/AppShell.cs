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
        tabBar.Items.Add(new ShellContent { Title = "Ölçüm", Route = "measurement", Icon = "tab_measure.png", Content = measurementPage });
        tabBar.Items.Add(new ShellContent { Title = "Koli Tipi", Route = "boxtypes", Icon = "tab_boxtype.png", Content = boxTypePage });
        tabBar.Items.Add(new ShellContent { Title = "Paketle", Route = "packing", Icon = "tab_packing.png", Content = packingPage });
        tabBar.Items.Add(new ShellContent { Title = "Sorgula", Route = "inquiry", Icon = "tab_inquiry.png", Content = inquiryPage });
        tabBar.Items.Add(new ShellContent { Title = "Ayarlar", Route = "settings", Icon = "tab_settings.png", Content = settingsPage });

        Items.Add(tabBar);
    }
}

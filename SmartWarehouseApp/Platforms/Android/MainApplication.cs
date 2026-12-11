using Android.App;
using Android.Runtime;

namespace SmartWarehouse.Client;

#if DEBUG
[Application(NetworkSecurityConfig = "@xml/network_security_config_debug")]
#else
[Application(NetworkSecurityConfig = "@xml/network_security_config")]
#endif
public class MainApplication : MauiApplication
{
	public MainApplication(IntPtr handle, JniHandleOwnership ownership)
		: base(handle, ownership)
	{
	}

	protected override MauiApp CreateMauiApp() => MauiProgram.CreateMauiApp();
}

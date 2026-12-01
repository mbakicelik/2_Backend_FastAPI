using System;
using System.Collections.Generic;
using System.ComponentModel;
using System.Runtime.CompilerServices;
using System.Threading.Tasks;
using System.Windows.Input;
using Microsoft.Maui.ApplicationModel;
using Microsoft.Maui.Controls;
using SmartWarehouse.Client.Services;

namespace SmartWarehouse.Client.ViewModels;

public abstract class BaseViewModel : INotifyPropertyChanged
{
    private bool _isBusy;
    private string _statusMessage = string.Empty;

    protected IFileLoggerService? Logger { get; }

    protected BaseViewModel(IFileLoggerService? logger = null)
    {
        Logger = logger;
    }

    public event PropertyChangedEventHandler? PropertyChanged;

    public bool IsBusy
    {
        get => _isBusy;
        set => SetProperty(ref _isBusy, value);
    }

    public string StatusMessage
    {
        get => _statusMessage;
        set => SetProperty(ref _statusMessage, value);
    }

    protected bool SetProperty<T>(ref T backingStore, T value, [CallerMemberName] string propertyName = "")
    {
        if (EqualityComparer<T>.Default.Equals(backingStore, value))
            return false;
        backingStore = value;
        OnPropertyChanged(propertyName);
        return true;
    }

    protected void OnPropertyChanged([CallerMemberName] string propertyName = "") =>
        PropertyChanged?.Invoke(this, new PropertyChangedEventArgs(propertyName));

    protected void HandleCommandError(Exception ex, string context)
    {
        Logger?.Error(context, ex);
        StatusMessage = $"{context}: {ex.Message}";
        MainThread.BeginInvokeOnMainThread(async () =>
        {
            try
            {
                var page = Application.Current?.Windows is { Count: > 0 } ? Application.Current.Windows[0].Page : null;
                if (page != null)
                {
                    await page.DisplayAlertAsync("İşlem Uyarısı", $"{context}\n\n{ex.Message}", "Tamam");
                }
            }
            catch
            {
                // Uyarı penceresi gösterilemezse StatusMessage yine görünür kalır.
            }
        });
    }
}

/// <summary>
/// P0-6: async void komutlarda yakalanmamış istisna çökmesini engelleyen güvenli komut sınıfı.
/// </summary>
public class SafeAsyncRelayCommand : ICommand
{
    private readonly Func<object?, Task> _execute;
    private readonly Predicate<object?>? _canExecute;
    private readonly Action<Exception>? _onError;
    private bool _isExecuting;

    public SafeAsyncRelayCommand(Func<Task> execute, Action<Exception>? onError = null, Func<bool>? canExecute = null)
        : this(_ => execute(), onError, canExecute != null ? _ => canExecute() : null)
    {
    }

    public SafeAsyncRelayCommand(Func<object?, Task> execute, Action<Exception>? onError = null, Predicate<object?>? canExecute = null)
    {
        _execute = execute;
        _onError = onError;
        _canExecute = canExecute;
    }

    public event EventHandler? CanExecuteChanged;

    public bool CanExecute(object? parameter) => !_isExecuting && (_canExecute?.Invoke(parameter) ?? true);

    public async void Execute(object? parameter)
    {
        if (!CanExecute(parameter)) return;
        try
        {
            _isExecuting = true;
            CanExecuteChanged?.Invoke(this, EventArgs.Empty);
            await _execute(parameter);
        }
        catch (Exception ex)
        {
            _onError?.Invoke(ex);
        }
        finally
        {
            _isExecuting = false;
            CanExecuteChanged?.Invoke(this, EventArgs.Empty);
        }
    }
}

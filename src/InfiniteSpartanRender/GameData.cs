using Microsoft.Extensions.Options;

namespace InfiniteSpartanRender;

// The game data's version (CacheGeneration.DataVersion), read once per process and shared: the render ids
// (RenderService) and the import and bake keys (BlenderRunner, through ISR_DATA_VERSION) must name the same data.
// PublicationOnly: a failed read is not cached, the next use reads again.
public sealed class GameData(IOptions<RenderOptions> options)
{
    private readonly Lazy<string> _version = new(() => CacheGeneration.DataVersion(options.Value.DataDirectory), LazyThreadSafetyMode.PublicationOnly);

    public string Version => _version.Value;
}

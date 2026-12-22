namespace InfiniteSpartanRender.Tests;

// What the integration tests keep for a person to look at: the CI job uploads the ISR_ARTIFACTS folder.
internal static class ModelPictures
{
    /// <summary>Copies a file into the uploaded folder (nothing outside CI, where ISR_ARTIFACTS is not set).</summary>
    public static void Keep(string file)
    {
        var folder = Environment.GetEnvironmentVariable("ISR_ARTIFACTS");
        if (string.IsNullOrEmpty(folder)) return;
        Directory.CreateDirectory(folder);
        File.Copy(file, Path.Combine(folder, Path.GetFileName(file)), overwrite: true);
    }

    /// <summary>
    /// Pictures a model with blender/model_view.py and keeps the pictures: &lt;name&gt;-shape.png (grey studio shading:
    /// the shape and its normals, where a rounded hard edge shows) and &lt;name&gt;-look.png (its materials). <paramref
    /// name="what"/> is a weapon's name (its node alone), "court" (what stands near the court's centre, close up) or
    /// null (the whole model).
    /// </summary>
    // A model's copy without EXT_meshopt_compression (blender/optimize/plain.mjs), or the model itself when it has none
    private static async Task<string> PlainAsync(string repo, string work, string model, string name)
    {
        var bytes = await File.ReadAllBytesAsync(model);
        if (!System.Text.Encoding.UTF8.GetString(bytes, 20, Math.Min(bytes.Length - 20, BitConverter.ToInt32(bytes, 12))).Contains("EXT_meshopt_compression", StringComparison.Ordinal))
            return model;
        var plain = Path.Combine(work, name + "-plain.glb");
        var start = new System.Diagnostics.ProcessStartInfo("node") { RedirectStandardOutput = true, RedirectStandardError = true };
        foreach (var arg in new[] { Path.Combine(repo, "blender", "optimize", "plain.mjs"), model, plain })
            start.ArgumentList.Add(arg);
        using var node = System.Diagnostics.Process.Start(start)!;
        var output = node.StandardOutput.ReadToEndAsync();
        var errors = node.StandardError.ReadToEndAsync();
        await node.WaitForExitAsync();
        Assert.That(node.ExitCode, Is.Zero, $"{name}: no plain copy of {model} to picture: {await output}{await errors}");
        return plain;
    }

    public static async Task PictureAsync(string work, string model, string name, string? what = null)
    {
        var dir = new DirectoryInfo(AppContext.BaseDirectory);
        while (dir is not null && !File.Exists(Path.Combine(dir.FullName, "InfiniteSpartanRender.slnx"))) dir = dir.Parent;
        Assert.That(dir, Is.Not.Null, "InfiniteSpartanRender.slnx not found above the test output");
        // Blender's glTF importer has no meshopt decoder (io_scene_gltf2: "Extension ... is not available"): a compressed
        // model (the light model, a court) is pictured from its plain copy
        model = await PlainAsync(dir!.FullName, work, model, name);
        var start = new System.Diagnostics.ProcessStartInfo(new RenderOptions().BlenderPath) { RedirectStandardOutput = true, RedirectStandardError = true };
        // --python-use-system-env as the service runs Blender: without it Blender ignores PYTHONPYCACHEPREFIX, and Python
        // writes its bytecode beside Blender's own modules, on the runner's read-only root (each try a Falco warning)
        foreach (var arg in new[] { "-b", "--factory-startup", "--python-use-system-env", "--python-exit-code", "1", "--python", Path.Combine(dir!.FullName, "blender", "model_view.py"), "--", model, Path.Combine(work, name) })
            start.ArgumentList.Add(arg);
        if (what is not null) start.ArgumentList.Add(what);
        using var blender = System.Diagnostics.Process.Start(start)!;
        var output = blender.StandardOutput.ReadToEndAsync();
        var errors = blender.StandardError.ReadToEndAsync();
        // A picture takes a minute or two: one that hangs is stopped, and says so, rather than holding the runner
        using var limit = new CancellationTokenSource(TimeSpan.FromMinutes(15));
        try
        {
            await blender.WaitForExitAsync(limit.Token);
        }
        catch (OperationCanceledException)
        {
            blender.Kill(entireProcessTree: true);
            Assert.Fail($"{name}: Blender took over 15 minutes to picture {model}");
        }
        Assert.That(blender.ExitCode, Is.Zero, await output + await errors);
        foreach (var picture in new[] { $"{name}-shape.png", $"{name}-look.png" })
        {
            var path = Path.Combine(work, picture);
            Assert.That(new FileInfo(path).Length, Is.GreaterThan(20_000), $"{picture}: a model, not an empty frame");
            Keep(path);
        }
    }
}

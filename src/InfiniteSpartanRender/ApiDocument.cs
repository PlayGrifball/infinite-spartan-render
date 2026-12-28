using Microsoft.AspNetCore.OpenApi;
using Microsoft.OpenApi;

namespace InfiniteSpartanRender;

// The OpenAPI document (/swagger/v1/swagger.json), as ASP.NET Core generates it.
public static class ApiDocument
{
    // A request whose body is a file, sent as it is: said of the operation itself, as the generator would name the file's
    // schema after a form's.
    public static Task TakesAFile(OpenApiOperation operation, string contentType)
    {
        var file = new OpenApiMediaType { Schema = new OpenApiSchema { Type = JsonSchemaType.String, Format = "binary" } };
        operation.RequestBody = new OpenApiRequestBody { Required = true, Content = new Dictionary<string, IOpenApiMediaType> { [contentType] = file } };
        return Task.CompletedTask;
    }

    public static void Configure(OpenApiOptions options)
    {
        // Schemas are named by the type's full name.
        options.CreateSchemaReferenceId = type =>
            OpenApiOptions.CreateDefaultSchemaReferenceId(type) is null ? null : type.Type.FullName;
        options.AddDocumentTransformer((document, _, _) =>
        {
            document.Info = new OpenApiInfo { Title = "Infinite Spartan Render", Version = "v1" };
            // No server list: the generator would write the address it saw, which behind a TLS proxy it does not
            // trust is http. Without one, clients use the address they got the document from.
            document.Servers = null;
            return Task.CompletedTask;
        });
        options.AddSchemaTransformer((schema, context, _) =>
        {
            // ASP.NET Core's JSON options also read a number sent as a string, which the generator spells out as
            // "integer or string" with a pattern. The document says number; what the server accepts is unchanged.
            if (schema.Type is { } type && (type & (JsonSchemaType.Integer | JsonSchemaType.Number)) != 0
                && (type & JsonSchemaType.String) != 0)
            {
                schema.Type = type & ~JsonSchemaType.String;
                schema.Pattern = null;
            }
            // A computed property is only ever in answers.
            if (context.JsonPropertyInfo is { Set: null, AssociatedParameter: null })
                schema.ReadOnly = true;
            return Task.CompletedTask;
        });
    }
}

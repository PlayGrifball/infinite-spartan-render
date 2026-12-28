using Microsoft.AspNetCore.OpenApi;
using Microsoft.OpenApi;

namespace InfiniteSpartanRender;

// The OpenAPI document (/swagger/v1/swagger.json), as ASP.NET Core generates it.
public static class ApiDocument
{
    public static void Configure(OpenApiOptions options)
    {
        // Schemas are named by the type's full name; a body that is a file (POST /matches) is none of them.
        options.CreateSchemaReferenceId = type =>
            type.Type == typeof(Stream) || OpenApiOptions.CreateDefaultSchemaReferenceId(type) is null ? null : type.Type.FullName;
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

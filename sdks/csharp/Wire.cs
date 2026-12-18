using System.Text.Json;
using System.Text.Json.Serialization;

namespace Proofline;

/// <summary>Default means omitted. Construct with null to explicitly clear a field.</summary>
public readonly record struct Optional<T>
{
    public bool IsSet { get; }
    public T Value { get; }

    public Optional(T value) => (Value, IsSet) = (value, true);
    public static implicit operator Optional<T>(T value) => new(value);
}

internal sealed class OptionalConverter<T> : JsonConverter<Optional<T>>
{
    public override Optional<T> Read(ref Utf8JsonReader reader, Type type, JsonSerializerOptions options)
        => new(JsonSerializer.Deserialize<T>(ref reader, options)!);

    public override void Write(Utf8JsonWriter writer, Optional<T> field, JsonSerializerOptions options)
        => JsonSerializer.Serialize(writer, field.Value, options);
}

public interface IWireString<T>
{
    static abstract T FromWire(string value);
    string WireValue { get; }
}

internal sealed class WireStringConverter<T> : JsonConverter<T> where T : IWireString<T>
{
    public override T Read(ref Utf8JsonReader reader, Type type, JsonSerializerOptions options)
        => T.FromWire(reader.GetString() ?? throw new JsonException());

    public override void Write(Utf8JsonWriter writer, T value, JsonSerializerOptions options)
        => writer.WriteStringValue(value.WireValue ?? throw new JsonException("Uninitialized enum"));
}

internal abstract class ChoiceConverter<T> : JsonConverter<T> where T : class
{
    protected abstract T Decode(JsonElement element, JsonSerializerOptions options);
    protected abstract object Payload(T value);

    public override T Read(ref Utf8JsonReader reader, Type type, JsonSerializerOptions options)
        => Decode(JsonElement.ParseValue(ref reader), options);

    public override void Write(Utf8JsonWriter writer, T value, JsonSerializerOptions options)
        => JsonSerializer.Serialize(writer, Payload(value), options);

    protected static bool Has(JsonElement element, params string[] keys)
    {
        if (element.ValueKind == JsonValueKind.Array)
            return element.EnumerateArray().All(item => Has(item, keys));
        return element.ValueKind == JsonValueKind.Object && keys.All(key => element.TryGetProperty(key, out _));
    }
}

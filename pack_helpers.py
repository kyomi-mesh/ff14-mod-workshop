import hashlib, json, shutil, struct, uuid
from dataclasses import dataclass
from pathlib import Path
from zipfile import ZipFile, ZipInfo
EQUIPMENT=""
PACKAGE_PREFIX=""
def check(condition, message):
    if not condition:
        raise ValueError(message)


def normalized(path):
    return path.replace("\\", "/").lower()


def lookup_members(archive):
    files = [entry for entry in archive.infolist() if not entry.is_dir()]
    members = {normalized(entry.filename): entry for entry in files}
    check(len(members) == len(files), f"包内文件路径重复 {archive.filename}")
    return members


def read_json(archive, member):
    return json.loads(archive.read(member))


def option_named(group, name):
    choices = [option for option in group["Options"] if option["Name"] == name]
    check(len(choices) == 1, f"无法唯一识别选项 {group['Name']} / {name}")
    return choices[0]


def shoe_material(variant, letter):
    return f"{EQUIPMENT}/material/{variant}/mt_c0201e0243_sho_{letter}.mtrl"


def tex_request(path, flags):
    if not flags & 0x8000:
        return path
    directory, slash, name = path.rpartition("/")
    return f"{directory}{slash}--{name}"


def material_textures(data):
    _, file_size, dataset_size, strings_size, shader_offset, textures, uv, colors, extra = struct.unpack_from(
        "<IHHHHBBBB", data
    )
    start = 16 + 4 * (textures + uv + colors)
    end = start + strings_size
    check(file_size == len(data) and end + extra + dataset_size <= len(data), "MTRL 头部与文件长度不一致")
    check(0 <= shader_offset < strings_size, "MTRL 着色器路径超出字符串表")
    check(data[start + shader_offset:end].split(b"\0", 1)[0].endswith(b".shpk"), "MTRL 着色器路径无效")
    result = []
    for i in range(textures):
        path_offset, flags = struct.unpack_from("<HH", data, 16 + 4 * i)
        offset = start + path_offset
        terminator = data.find(b"\0", offset, end)
        check(terminator != -1, "MTRL 纹理路径超出字符串表")
        path = data[offset:terminator].decode("ascii")
        check(path.endswith(".tex"), f"MTRL 纹理路径无效 {path}")
        result.append((offset, path, flags))
    return result


def validate_tex(archive, entry):
    with archive.open(entry) as stream:
        header = stream.read(80)
    attributes, format_code, width, height, depth, mips, array_size = struct.unpack_from("<IIHHHBB", header)
    check(attributes & 0x3C00000 == 0x800000 and depth == 1 and array_size == 0, f"非 2D TEX {entry.filename}")
    check(format_code == 0x1450, f"非本单资源使用的 BGRA8 TEX {entry.filename}")
    check(width and height and 1 <= mips <= 13, f"TEX 尺寸或 mip 数无效 {entry.filename}")
    offsets = struct.unpack_from("<13I", header, 28)
    expected = 80
    for index in range(mips):
        check(offsets[index] == expected, f"TEX mip 偏移无效 {entry.filename}")
        expected += 4 * max(1, width >> index) * max(1, height >> index)
    check(expected == entry.file_size, f"TEX 像素数据长度无效 {entry.filename}")
    return f"{width}x{height}, {mips} mip, BGRA8"


@dataclass(frozen=True)
class TextureAsset:
    archive: ZipFile
    entry: ZipInfo
    layout: str


class Assets:
    def __init__(self, reserved):
        self.materials = {}
        self.textures = {}
        self.private = {}
        self.reserved = reserved
        self.native = set()

    def private_texture(self, family, original_path, flags):
        prefix = f"{EQUIPMENT}/texture/yt_"
        suffix = ".tex"
        length = len(original_path) - len(prefix) - len(suffix)
        if length<8:
            prefix="chara/ws/"
            length=len(original_path)-len(prefix)-len(suffix)
        check(length>=8, f"纹理路径过短，无法无损重定位 {original_path}")
        original_request = tex_request(original_path, flags)
        token = hashlib.sha256(f"{family}/{original_request}".encode("ascii")).hexdigest()
        path = f"{prefix}{token[:length]}{suffix}"
        request = tex_request(path, flags)
        owner = (family, original_request)
        check(request not in self.reserved, f"私有 TEX 路径与 A 的现有映射冲突 {request}")
        check(self.private.setdefault(request, owner) == owner, f"私有 TEX 路径冲突 {request}")
        return path, request

    def add_material(self, archive, members, mapping, source_game, target_game, family, files):
        member = members[normalized(mapping[source_game])]
        original = archive.read(member)
        patched = bytearray(original)
        expected_requests = set()
        for offset, path, flags in material_textures(original):
            original_request = normalized(tex_request(path, flags))
            if original_request not in mapping:
                self.native.add(original_request)
                continue
            tex_entry = members[normalized(mapping[original_request])]
            new_path, request = self.private_texture(family, path, flags)
            patched[offset:offset + len(path)] = new_path.encode("ascii").ljust(len(path), b"\0")
            # 两种外观各用独立游戏路径。相同来源的纹理字节在新包内只存一份。
            identity = hashlib.sha256(normalized(tex_entry.filename).encode("utf-8")).hexdigest()[:12]
            tex_folder = "shoe" if family == "shoe" else "stockings"
            texture_path = f"{PACKAGE_PREFIX}/{tex_folder}/tex/{identity}.tex"
            if texture_path not in self.textures:
                self.textures[texture_path] = TextureAsset(archive, tex_entry, validate_tex(archive, tex_entry))
            asset = self.textures[texture_path]
            check(asset.archive is archive and asset.entry == tex_entry, f"包内 TEX 路径冲突 {texture_path}")
            check(files.setdefault(request, texture_path) == texture_path, f"同一选项存在相互冲突的 TEX 映射 {request}")
            expected_requests.add(request)

        cooked = bytes(patched)
        check(len(cooked) == len(original), f"MTRL 长度变化 {source_game}")
        actual_requests = {normalized(tex_request(path, flags)) for _, path, flags in material_textures(cooked)}
        check(actual_requests - self.native == expected_requests, f"重写后 MTRL 纹理引用不匹配 {source_game}")
        target_path = f"{PACKAGE_PREFIX}/{family}/mtrl/{target_game.rsplit('/', 2)[1]}/{Path(target_game).name}"
        check(target_path not in self.materials and target_game not in files, f"MTRL 路径冲突 {target_game}")
        files[target_game] = target_path
        self.materials[target_path] = cooked


def base_maps(meta):
    containers = [meta.get("DefaultData", {})]
    for group in meta["Groups"]:
        containers.extend(group.get("Options", []))
        containers.extend(group.get("Containers", []))
    return [container.get("Files", {}) for container in containers]


def make_option(identifier, group, name, files=None):
    result = {"Id": str(uuid.uuid5(identifier, f"option/{group}/{name}")), "Name": name}
    if files:
        result["Files"] = {game: package.replace("/", "\\") for game, package in files.items()}
    return result


def make_group(identifier, name, group_type, priority, options, default=0, **extra):
    return {"Type": group_type, "Id": str(uuid.uuid5(identifier, f"group/{name}")), "Name": name,
            "Priority": priority, "DefaultSettings": default, "Options": options, **extra}


def setting(option):
    return {"Type": "Setting", "Setting": option["Id"]}


def model_asset(name):
    return f"{PACKAGE_PREFIX}/mdl/{name}.mdl"


def write_entry(archive, entry, destination, path):
    with archive.open(entry) as source, destination.open(path, "w") as target:
        shutil.copyfileobj(source, target, length=1024 * 1024)

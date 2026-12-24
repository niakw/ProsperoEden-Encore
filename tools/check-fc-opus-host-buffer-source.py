#!/usr/bin/env python3
"""Exact engine-selected FC-family Opus host-buffer source contract.

Upstream evidence: Eden Issue-Reports #684 reproduces a host libopus overflow
in FC26. This gate proves the engine pin selects the reviewed Encore adaptation;
it does not claim FC27 or PS5 runtime validation.
"""
from pathlib import Path
import subprocess

ROOT=Path(__file__).resolve().parents[1]
VENDOR=ROOT/"vendor"
PINS={"a946785d1ad02752ae47f9b32032e99bdbb53e02","db33f8ad0c325c84bd80047d992fafa5c2908151","0264f2ae94ef5889e8585171b5bfcb11fd3659ff","bc78a7610425e95d6645685cbd023a67b729ec24","7b7c4d2a37f9b0b248d3f3d6d9cce40596ed0c99","b9f6052a65ef01e23ca4a46ba1654ed3a58cf181","76c5efe8cc6d706e1c2ab0a00ddcce96e2d0adf3","6f4bb38594b273fe7cc4fba960dfe62cdb9f508e","4572e581d011c444fd59428d5c042098f05dcfca","f7ee793f1ee1bb1c2b1a35f68073844163658262","3f019c64c2907ac3e84baa9b6200de8898f30636","f0324324768bdc090a003079bbf121df862bc7f7","0ae51658a5d93e368408cad2484b99083ed7309f","697159fd0c183f8a164d0493929ae3b4bcb391d1","b1bb49abea63b6664e0945df8431e10aac128c2f","89d70eb505594447b3ca98658311002e74dac8ad", "b68126c9cd95eef6c6656ff6d7834c62c092aa46", "0fc157b7ccef428e675ff945bc48eceb08fff607", "42459a7893c51a178ecd0c2f74f3951cc20fa12d", "d1f8696448ed481e36380c3ea8431e3dc722304e", "c5614d3c7ef75958965bac93c9e343eccdbc0fbe", "67926ea4b6960eefebf0427929cf299e8e056013", "50a849a93494f442d47573b8ce8b8797c3cecd26", "2c85d0e8ed192c5eec79423e6be8d883fa0bd7ab", "053acc8ddf30fe65f6376564bbd6efef58f07ddc", "ffa519db0f68fb0d5d2acf791e381c898a34a175", "9e38066a508716fd959477eccf32c7fb2fde3356", "e298a9b05732346141b685eb4c9850bfa02d9e58","f7ccfda091fd7429f44159318a07391881a3e7c0","92c480e17fedecc21ab4882b76e8507b5aed3771","7039d7752c5d8b1a53db50be0d8f2f7803867e13","d3fca0aa188052f0efd2bad102950aeaeeb36ab0","dfc39fcc087738955b0373b45fa97facdeb2fc47","b806bc497049819e716ef6de81f2a85312b188ce","970d3be95648bb3424524d8873f26caa76539371","820f07648bdae57e3db3c82b7748eb3e10ea25a4","5def2e814a892eed297308eeab5ae7b659f06f49","ffd16d952a99b69a7761d0be9cbf05749ccf2786","3cd3aa12cdc396e21ad921e5d5f17ed33258ca33", "6d221278781b04d23b0299604986c5bcc1550bda", "fda21a195340878d2d897f721c0d7197c5e13a11", "a80c0391f288ae3db1613956724a27d1020265d5", "3096466b550403c5a82c7ca4bc4628ecc0595680", "b2ffbbd100c0fe7163702e0c2cb937a7240446e0", "bd26ec48094827a397390021d5faf558dc8b2092", "acbb26d5078008c27a157b83e2f74fe469cddf33", "cb90d1e69774ff8b7502bd53abc75a781fef1a87", "676edb49c54b2f5d1362c30b67e84f054e0f6cc7", "ec82b82cb2c5075082008fb3c869659036d65cb2", "37816cb7a520ed894477823ebb6e468e7b125fe8", "46d8f367767a980afd3da103f85d594dd80171ee", "1b4cc439e056bc125e113847357820cdf6131856", "0f1b0d323549e140e58e89ca225b5a6815482f4c", "490bd8753abd3ff6ad1bcbb18b9388d1ed971f86", "09179f5fb073b1e9b974360173977623082168f5", "939dc94585eb0cf198135dcc27fdb09ec9929775", "b5af729b325b521bd58b7bf9771f3f0d1894f909", "77793ce7d4d772c07f635181260a585bc44716c8", "42c6528da65085b264ec9ef0a198eee757e435d7", "b420e5524077bbbc6429c1ddd7b5f4e1ed71f131", "b7d0b6b1586d3635f2adaf2dd834db758141a122", "5775d8cb4ce2e7d5badaa6747f0dfca9d58269fd", "e31275af0f59e9ebdd8bf8607d8fa3027439eef7", "3075a86d381c1db082281c5cab035ec82601b69c", "8b31ceea6c088d9ab5d7d994648d3c7dc5352c08", "aa11666ce756afd9f177253deb215a4190d390ff", "38997bee77e8b1814fb3710c46723e01599c5d98", "7f5a52744358079cb900df9033e129b1fef97106", "6eea9d05498c6f12b4f100dd247f9aa326944b16", "36253a588502eac267c7583b645a3a424e44cbdb", "d43d910c60a00889e4205e9f50adc91faa96108a", "d58ba2a1fc298c42b674555498bfd6ecde1092ea", "0d4e9a05b2075b08d225320124d4040e6117a666", "090fe5caa415b72360977a22d19ec90b5d73c84e", "81a1e14fd915a03d2677c62b6b59c2a8d84a6ffd", "e42d5045c2a79b11bd9704fc2379b945dcbf8eeb", "1843fb35fdc474c52378a2ca58f5d14a45046a64", "0d38324d67d5076eb70014f81beeee9a3ad3683a", "6e590fdf27b935b401b22590281f6b96f755b79e", "44a88863985e824558912c7a13f6c823c62675b1", "32d5406ac749ded61ff1037f12072fa42cb0af59", "d0b40d432482d952befc5529b307bc26c5d29306","36fd92f41b676c7dfcfb5a893c24a3019c02ec9b","e8ea073b21f81690d938f1d81d7beb6775ab2281","232664725a53bbc90cd408391d3d9828583863d9","ed7741586ec999621993d395e662b3c2677443a8","974f984ec18d02ca695bdcec897d7926e0ba5f58","c41786f8d5e404b591d0ec62ab95e9b5b4f8d153","e6398fdb275f333477c928f0db18e9a85d95bfc3","7f7048afe71fc700e161740fb7776d7db5e12fc8","092a4387830270f2d081d9fe4ba074804bb9ad39","f09fbf1274c486f89954c8477fb606d2505de1c7","f6466ff6360687b97fd0c54f432c49738ddf08b1","31901901fea44ac350e32c43b2b8c235b79f5356","ace47c2a180b0b613ef152bb08081fa60a247099","5e7dfd096717f0ad2ad596158f0f95b5d99de339","e83e7970bffb21c1c48ea5c552468255dda444a7","8a76f35b6235b563141f93a60b62127327201423","d26e1c22d907ce45578ebece7b163481f528f294","5b66315c759d3594ecca0a203aadea47c77c51cf","3a6c09592c9f7d78f9280c28145a6d11f6b67bbc","d6587f729806bcf48bde90c26a6b75f52c9163cc","6a38835f79b4cb4c12da8247f753ef7e27498963","c10da773002644a2f1d66b52a5d172e9cb6f6db8","cf30f9658b12a51a3bb130768d0412da9cc43f4d","0f33ed47fc22f7fa849f616955376d98b5c33bf6","0e9f3d8eed9dd9c2ff2d572e4610f4952e89d513","b84c3be4ab3ed168b03e4710871317b3d23eb1b9","cbb156c642c62365895334fe80ea3e10b142c43a","05ab959b4362f316e8afa7b392702f9488877709","377f6d25fe926dc8f46a025e272bb6ba77f6ee41","990143072ce53d378212465cdec5bf4088c11f25","65f1be7b30f5fb3d7a4853a3d2a597c31b5d6ef8","2c0c214f46cfcbbef619ab2bfdc9feb6f2187b24","60c1f5a42f3c07437a12a5213c464704a024f432","31616a9b8a7828444ca5bc8ae084778a49d235e3","7670a4f0f44e8d3eb80e0b02b4bc6c9be72e3836","7a4ee755482b0e18fc8c601e4f4dd4ef2d0bcda1","92fad039d67562bf17ff1452908bc8de67cc822d","99979d4531a5ee26844705285665c08c6cabd19b","cd77013bbf759db1ef191cae1ac2e3e48161da71","e6c9b77b487f45f48df771b31b407ba35b6498f2","885eb38a4b5b63876d10897279340f0c678e5807","30c03adf8911d978b8b6b2dc82b7bdac0f2a7d17","95bf26c08978ffd20fa0c9df68c60b6c4b8777cf","c314705f0206568e55f652c6a0261306bbc12b98","818f424550e827c2503fa373e604e94288b9da09","ca0eb9ba7229ce98675ba6ca3397c0efd17db930","3f4bebb4a99ff4645c0013ec45b529e86c7d7479","faee01ac690eb438e62f0a9d50ed8964dda38217","f4d5af198b7ead5988d44d575b12330eb9c89bcb","743a30006b0cd9189d13f1a88840fa064a4cc677","d133ef6b0b3cd377c768cfd85c770345eace9f38","8d143199b35ab51a1fb56f535de05278eaffacd6","a09295e9aa975a0a78675ff60da2cf4b4beaf01c","2f9e19e9495bf7708466cfe1fa8bb0b3609abb6d"}
selected=subprocess.check_output(["git","rev-parse","HEAD:vendor"],cwd=ROOT,text=True).strip()
checked=subprocess.check_output(["git","-C",str(VENDOR),"rev-parse","HEAD"],text=True).strip()
assert selected==checked and selected in PINS,(selected,checked)

owners={
 "encore-active/eden/src/audio_core/opus/decoder.cpp":
     "108816d5271cf320dd1b4667c79da1e04fe60ebc",
 "encore-active/eden/src/audio_core/opus/hardware_opus.cpp":
     "bc65602591b35bb1c3e683953c35152bc5ac5f6e",
}
for path,expected in owners.items():
 actual=subprocess.check_output(["git","-C",str(VENDOR),"hash-object",path],text=True).strip()
 assert actual==expected,(path,expected,actual)

decoder=(VENDOR/"encore-active/eden/src/audio_core/opus/decoder.cpp").read_text()
hardware=(VENDOR/"encore-active/eden/src/audio_core/opus/hardware_opus.cpp").read_text()
assert decoder.count("std::max<u64>(transfer_memory_size, host_work_size)") == 2
assert decoder.count("work_size + buffer_size") == 2
assert decoder.count("* sizeof(s16)") >= 2
assert "hardware_opus.GetWorkBufferSize(params.channel_count)" in decoder
assert "hardware_opus.GetWorkBufferSizeForMultiStream(" in decoder
assert "shared_buffer.resize(transfer_memory_size" not in decoder
capacity="output_data_size / (static_cast<u64>(channel_count) * sizeof(s16))"
assert hardware.count(capacity) == 2
assert "R_UNLESS(channel_count > 0 && channel_count <= shared_memory.channel_mapping.size()," in hardware
assert "ASSERT(channel_count <= shared_memory.channel_mapping.size())" not in hardware
print("FC_OPUS_ENGINE_SELECTED_SOURCE_PASS exact_pin=1 owners=2 byte_pcm=1 host_state=1 samples_per_channel=1 console_pending=1")

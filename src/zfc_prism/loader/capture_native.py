# SPDX-License-Identifier: MIT
# Copyright (c) 2026 Wonder Lantern Z30 contributors
# https://github.com/WonderLantern/wonder-lantern-z30
"""Latch native orientation when a new movie mux context is configured.

The native video tkhd matrix slot owns the snapshot for that context. Header
finalization copies from it instead of sampling the camera at stop time.
The shared stock matrix, mvhd and audio tracks stay unchanged.
https://github.com/WonderLantern/wonder-lantern-z30/issues/3
"""
from ..assembly import assemble, constant, invoke

MATRIX_ADDRESS = 0x102EB50C
EXPECTED_MATRIX = bytes.fromhex(
    '00010000 00000000 00000000'
    '00000000 00010000 00000000'
    '00000000 00000000 40000000')
ROT90_MATRIX = bytes.fromhex(
    '00000000 ffff0000 00000000'
    '00010000 00000000 00000000'
    '00000000 00000000 40000000')


ROT180_MATRIX = bytes.fromhex(
    'ffff0000 00000000 00000000'
    '00000000 ffff0000 00000000'
    '00000000 00000000 40000000')
ROT270_MATRIX = bytes.fromhex(
    '00000000 00010000 00000000'
    'ffff0000 00000000 00000000'
    '00000000 00000000 40000000')

# Native pose IDs group 0/3 as landscape and 1/2 as portrait. Physical side
# mapping must be checked on the camera; do not infer it from simulated RAM.
POSE_DEGREES = (0, 90, 270, 180)
POSE_MATRICES = (EXPECTED_MATRIX, ROT90_MATRIX, ROT270_MATRIX, ROT180_MATRIX)
GET_ORIENTATION = 0x10218AD6
ORIENTATION_PREFIX = bytes.fromhex('ec48c16804200129')
ORIENTATION_ROOT = 0xC1807DDC
ORIENTATION_STATE = 0xC1D41FAC
CONFIGURE = 0x102ECAE2
CONFIGURE_PREFIX = bytes.fromhex('2de9f041f8b1f1b10a68')
CONFIGURE_RESUME = CONFIGURE + len(CONFIGURE_PREFIX)
CONFIGURE_ERROR = 0x102ECB28
VIDEO_MATRIX_COPY = 0x102EBF02
VIDEO_COPY_PREFIX = bytes.fromhex('aff6f8110ba8acf69eed')
VIDEO_COPY_RESUME = VIDEO_MATRIX_COPY + len(VIDEO_COPY_PREFIX)
VIDEO_MATRIX_OFFSET = 0x109
MEMCPY = 0x10198A48  # Aligned movie records only.
# The native ARM copy uses LDM/STM. The tkhd slot is only byte-aligned.
COPY_36 = """
    movs r2,#36;
    byte_loop: ldrb r3,[r1],#1; strb r3,[r0],#1;
    subs r2,#1; bne byte_loop;
"""
CONFIGURE_CAPACITY = 192
COPY_CAPACITY = 64


def configure_wrapper(address, matrices, enabled):
    return assemble(f'''
        push {{r3-r7,lr}}; mov r4,r0; bl body; mov r6,r0;
        cmp r6,#0; bne done;
        {constant('r0', enabled)} ldrb r0,[r0]; cmp r0,#1; bne landscape;
        {invoke(GET_ORIENTATION)}
        cmp r0,#3; bls known; landscape: movs r0,#0;
        known: movs r1,#36; mul r0,r0,r1;
        {constant('r1', matrices)} add r1,r0;
        addw r0,r4,#{VIDEO_MATRIX_OFFSET};
        {COPY_36}
        done: mov r0,r6; pop {{r3-r7,pc}};
        body: push {{r4-r8,lr}};
        cbz r0,invalid; cbz r1,invalid; ldr r2,[r1];
        {constant('r12', CONFIGURE_RESUME | 1)} bx r12;
        invalid: {constant('r12', CONFIGURE_ERROR | 1)} bx r12;
    ''', address, CONFIGURE_CAPACITY)


def copy_wrapper(address):
    # Native 160-byte frame, r4=context and r2=36 already exist at entry.
    return assemble(f'''
        cbz r4,stock; addw r1,r4,#{VIDEO_MATRIX_OFFSET}; b copy;
        stock: {constant('r1', MATRIX_ADDRESS)}
        copy: add r0,sp,#0x2c;
        {COPY_36}
        {constant('r12', VIDEO_COPY_RESUME | 1)} bx r12;
    ''', address, COPY_CAPACITY)


# Keep one file record alive for the whole GetObjectPropList value pass.
BUILDER = 0x1059C608
EXPECTED_PREFIX = bytes.fromhex('2de9f05f 9246 8346')
HANDLE_TO_FILE = 0x10335336
ACQUIRE_RECORD = 0x10459E20
RELEASE_RECORD = 0x10459B00
COUNT_ONLY = 0xC29B7750 + 0x7C
FOLDER_KIND = 2
VIRTUAL_KIND = 7
CAPACITY = 160


def mtp_wrapper(address, enabled):
    displaced = ','.join(str(value) for value in EXPECTED_PREFIX)
    return assemble(f'''
        push {{r3-r7,lr}}; mov r4,r0; mov r5,r1; mov r6,r2; movs r7,#0;
        {constant('r0', enabled)} ldrb r0,[r0]; cmp r0,#1; bne run;
        lsrs r0,r4,#27; cmp r0,#{FOLDER_KIND}; beq run; cmp r0,#{VIRTUAL_KIND}; beq run;
        {constant('r0', COUNT_ONLY)} ldr r0,[r0]; cmp r0,#0; bne run;
        mov r0,r4; {invoke(HANDLE_TO_FILE)} {invoke(ACQUIRE_RECORD)} mov r7,r0;
        run: mov r0,r4; mov r1,r5; mov r2,r6; bl body; mov r4,r0;
        cmp r7,#0; beq done; mov r0,r7; {invoke(RELEASE_RECORD)}
        done: mov r0,r4; pop {{r3-r7,pc}};
        body: .byte {displaced}; {constant('r12', (BUILDER + len(EXPECTED_PREFIX)) | 1)} bx r12;
    ''', address, CAPACITY)

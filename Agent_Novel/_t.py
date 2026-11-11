# -*- coding: utf-8 -*-
import io

L = io.open('client.js', encoding='utf-8').read().splitlines()
for k in range(3225, 3260):
    print(f"{k+1:5d}|{L[k]}")
